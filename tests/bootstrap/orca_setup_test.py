"""bootstrap.sh --orca (utils/lib/orca.sh): the shortcut preset merged into the user's file, Orca's agent
hooks turned off and the forwarding plugin loaded, each through the CLI the app installs, here a stub."""

import re
import sys
from pathlib import Path

import pytest

LIBS = ("utils/lib/common.sh", "utils/lib/status.sh", "utils/lib/orca.sh")
FILES = ("orca/keybindings.json", "orca/defaults.json", "orca/plugin", "utils/tools/orca_plugin.py",
         "docs/terminal-bindings.json", "herdr/bindings.json")
SETUP = 'INCOMPLETE=0; orca_setup; echo "incomplete=$INCOMPLETE"'
# contract: what Orca 1.4.261 answered `orca plugin dev load <dir> --json` for this plugin, recorded
# 2026-11-17: before the user approved it (exit 3) and after (exit 0). The home directory and the
# fingerprints are replaced, and `contributions` and `commands` are cut to two entries.
ASKS = Path(__file__).parent / "fixtures/orca/plugin-dev-load.approval-required.json"
APPROVED = Path(__file__).parent / "fixtures/orca/plugin-dev-load.approved.json"

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="Orca is set up on a Mac only")


@pytest.fixture
def box(phase):
    return phase(*FILES, libs=LIBS)


def bare(box) -> dict[str, str]:
    """The environment of a machine with no Orca: no app in the applications folder, no command on PATH."""
    apps = box.root / "Applications"
    apps.mkdir(exist_ok=True)
    return {"PATH": "/usr/bin:/bin", "BOOTSTRAP_APPS_DIR": str(apps)}


def orca(box, hooks_off: str = "exit 0", load: str = f"cat {ASKS}; exit 3") -> dict[str, str]:
    """The environment with the `orca` the app installs on PATH, as a stub that appends each call to
    `box.root / "calls"`. `hooks_off` and `load` are what `agent hooks off` and `plugin dev load` do; of the
    first only the exit status is read (0 on Orca 1.4.261 with the app open)."""
    bin_dir = box.root / "bin"
    bin_dir.mkdir()
    stub = bin_dir / "orca"
    stub.write_text(f"""#!/bin/sh
echo "$*" >> {box.root / "calls"}
case "$1 $2 $3" in
  "agent hooks off") {hooks_off} ;;
  "plugin dev load") {load} ;;
esac
""")
    stub.chmod(0o755)
    return {"PATH": f"{bin_dir}:/usr/bin:/bin"}


def test_only_the_orca_flag_plans_any_of_it_in_a_whole_installer_run(sandbox):
    # The flag reaches orca_setup through bootstrap.sh itself; a plain run names Orca nowhere.
    planned = "[dry-run] orca agent hooks off; orca plugin dev load"
    with_flag = sandbox.run(sandbox.home("o"), "--orca", "--dry-run")
    assert planned in with_flag, with_flag[-2000:]
    # Not the bare word: a checkout's own path may hold it.
    plain = sandbox.run(sandbox.home("p"), "--dry-run")
    assert not re.search(r"orca agent hooks|Orca installed|cask orca|\.orca/", plain), plain[-2000:]


# def test_a_machine_without_orca_would_install_it_and_writes_nothing_in_a_dry_run(box):
#     result = box.run(SETUP, dry=True, env=bare(box))
#     assert result.returncode == 0, result.stdout
#     assert "brew install --cask orca" in result.stdout and "incomplete=0" in result.stdout, result.stdout
#     assert f"[dry-run] merge orca/keybindings.json into {box.home}/.orca/keybindings.json" in result.stdout
#     assert not (box.home / ".orca").exists()


# def test_an_app_installed_without_its_command_gets_the_shortcuts_and_is_left_incomplete(box):
#     env = bare(box)
#     (box.root / "Applications/Orca.app").mkdir()
#     result = box.run(SETUP, env=env)
#     assert result.returncode == 0 and "incomplete=1" in result.stdout, result.stdout
#     assert "brew install" not in result.stdout and "no orca command on PATH" in result.stdout
#     # A file made here has the shape of one Orca made: its three platforms.
#     made = json.loads((box.home / ".orca/keybindings.json").read_text())
#     assert list(made["platforms"]) == ["darwin", "linux", "win32"] and made["platforms"]["darwin"]["tab.close"] == []


# def test_the_preset_is_merged_and_the_users_other_shortcuts_stay(box):
#     env = orca(box)
#     keys = box.home / ".orca/keybindings.json"
#     keys.parent.mkdir()
#     mine = {"zoom.reset": ["Mod+0"], "tab.rename": ["Mod+Shift+L"], "tab.close": ["Mod+Shift+W", "Ctrl+F4"]}
#     keys.write_text(json.dumps({"version": 1, "keybindings": {}, "platforms": {"darwin": mine, "linux": {"a": ["b"]}}}))
#     keys.chmod(0o600)
#     result = box.run(SETUP, env=env)
#     assert result.returncode == 0 and "incomplete=0" in result.stdout, result.stdout
#     merged = json.loads(keys.read_text())
#     mac = merged["platforms"]["darwin"]
#     # The preset's entries are in: Orca's defaults are off the forwarded chords.
#     assert mac["workspace.create"] == ["Mod+N"] and mac["terminal.splitRight"] == []
#     # An override of the user's own keeps what does not sit on a forwarded chord, and loses what does.
#     assert mac["zoom.reset"] == ["Mod+0"] and mac["tab.rename"] == [] and mac["tab.close"] == ["Ctrl+F4"]
#     assert merged["platforms"]["linux"] == {"a": ["b"]}
#     # The file keeps its mode, and the one it replaced is kept beside it.
#     [backup] = keys.parent.glob("keybindings.json.pre-bootstrap.*")
#     assert json.loads(backup.read_text())["platforms"]["darwin"] == mine
#     assert keys.stat().st_mode & 0o777 == 0o600 and [path.name for path in keys.parent.glob("*.tmp")] == []


# def test_orcas_hooks_are_turned_off_and_the_plugin_is_loaded_but_never_approved(box):
#     env = orca(box)
#     result = box.run(SETUP, env=env)
#     assert result.returncode == 0 and "incomplete=0" in result.stdout, result.stdout
#     plugin = box.repo / "orca/plugin"
#     assert (box.root / "calls").read_text().splitlines() == ["agent hooks off", f"plugin dev load {plugin} --json"]
#     # What Orca asks for is shown in its own words, with the command that approves it.
#     assert "- Runs its own code in a separate Node.js process on the Orca host" in result.stdout, result.stdout
#     assert "type and run commands in your terminals" in result.stdout
#     assert f"to approve, run: orca plugin dev load {plugin} --approve ap1-{'0' * 32}" in result.stdout


# def test_an_approved_plugin_is_reported_loaded_and_nothing_is_asked_again(box):
#     result = box.run(SETUP, env=orca(box, load=f"cat {APPROVED}"))
#     assert result.returncode == 0 and "incomplete=0" in result.stdout, result.stdout
#     assert f"ok       orca plugin loaded from {box.repo / 'orca/plugin'}" in result.stdout
#     assert "to approve, run" not in result.stdout and "runs nothing until" not in result.stdout


# def test_a_second_run_changes_nothing_and_keeps_no_backup(box):
#     env = orca(box)
#     box.run(SETUP, env=env)
#     keys = box.home / ".orca/keybindings.json"
#     first = keys.read_text()
#     result = box.run(SETUP, env=env)
#     assert result.returncode == 0 and keys.read_text() == first, result.stdout
#     assert "merged" not in result.stdout and list(keys.parent.glob("keybindings.json.pre-bootstrap.*")) == []


# def test_a_closed_app_leaves_the_run_incomplete_with_orcas_reason(box):
#     refused = "echo 'Orca is not running' >&2; exit 1"
#     result = box.run(SETUP, env=orca(box, hooks_off=refused, load="echo 'not json'; exit 1"))
#     assert result.returncode == 0 and "incomplete=1" in result.stdout, result.stdout
#     assert "agent status hooks not turned off: Orca is not running" in result.stdout
#     assert "plugin not loaded: not json" in result.stdout


# def test_a_shortcut_file_that_is_not_orcas_is_left_as_it_is(box):
#     keys = box.home / ".orca/keybindings.json"
#     keys.parent.mkdir()
#     keys.write_text("not json")
#     result = box.run(SETUP, env=orca(box))
#     assert "left as it is" in result.stdout and "incomplete=1" in result.stdout, result.stdout
#     assert keys.read_text() == "not json" and list(keys.parent.glob("keybindings.json.*")) == []
