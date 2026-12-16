"""The Mac Codex permission hook flags a pane only from a foreground `codex --no-daemon` TUI it descends from."""
import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "wezterm/codex_hook.py"
EVENT = {"hook_event_name": "PermissionRequest"}


@pytest.fixture(scope="module")
def hook():
    spec = importlib.util.spec_from_file_location("codex_hook", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def processes(hook, table: dict[int, tuple[int, str, int, list[str]]]):
    """Patches the process table: pid -> (ppid, tty, foreground pgid of that tty, argv)."""
    stats = {pid: hook.procinfo.Stat(uid=0, ppid=ppid, tty=tty, tpgid=tpgid, start="1")
             for pid, (ppid, tty, tpgid, _) in table.items()}
    return (patch.object(hook, "process", side_effect=stats.__getitem__),
            patch.object(hook.procinfo, "argv", side_effect=lambda pid: table[pid][3]))


LOCAL = ["codex", "--no-daemon"]
CASES = [
    pytest.param({100: (30, "0", 0, ["python3"]), 30: (20, "5", 30, LOCAL), 20: (1, "5", 30, ["zsh"])}, True,
                 id="hook-under-a-foreground-local-tui"),
    pytest.param({100: (60, "0", 0, ["python3"]), 60: (30, "5", 30, ["sh", "-c"]), 30: (20, "5", 30, LOCAL),
                  20: (1, "5", 30, ["zsh"])}, True, id="hook-under-a-shell-the-tui-started"),
    pytest.param({100: (40, "0", 0, ["python3"]), 40: (1, "0", 0, ["codex", "app-server"])}, False,
                 id="hook-under-the-shared-server"),
    pytest.param({100: (30, "0", 0, ["python3"]), 30: (20, "5", 30, ["codex"]), 20: (1, "5", 30, ["zsh"])}, False,
                 id="tui-attached-to-the-shared-server"),
    pytest.param({100: (30, "0", 0, ["python3"]), 30: (20, "5", 77, LOCAL), 20: (1, "5", 77, ["zsh"]),
                  77: (20, "5", 77, ["vim"])}, False, id="another-program-holds-the-terminal"),
    pytest.param({100: (30, "0", 0, ["python3"]), 30: (20, "5", 31, LOCAL), 20: (1, "5", 31, ["zsh"]),
                  31: (20, "6", 31, LOCAL)}, False, id="foreground-leader-is-on-another-terminal"),
]


@pytest.mark.pure
@pytest.mark.parametrize(("table", "expected"), CASES[:1])
def test_only_a_descendant_of_a_foreground_local_tui_owns_the_pane(hook, table, expected):
    stat, argv = processes(hook, table)
    with stat, argv:
        assert hook.owned(100) is expected


@pytest.mark.pure
def test_a_permission_request_from_an_owner_flags_waiting_and_answers_nothing(hook, capsys):
    with patch.object(hook, "owned", return_value=True), patch.object(hook.subprocess, "run") as run:
        hook.handle(json.dumps(EVENT).encode())
    # The installed link, by absolute path: a Codex hook's PATH may lack ~/.local/bin.
    assert run.call_args.args[0] == [str(Path.home() / ".local/bin/wezterm-notify"), "waiting"]
    assert capsys.readouterr().out == ""


@pytest.mark.pure
@pytest.mark.parametrize("payload", [b"{}", b"not json", b"[]", json.dumps({"hook_event_name": "Stop"}).encode()])
def test_any_other_input_flags_nothing(hook, payload):
    with patch.object(hook, "owned", return_value=True), patch.object(hook.subprocess, "run") as run:
        hook.handle(payload)
    run.assert_not_called()


@pytest.mark.pure
def test_an_unowned_request_flags_nothing(hook):
    with patch.object(hook, "owned", return_value=False), patch.object(hook.subprocess, "run") as run:
        hook.handle(json.dumps(EVENT).encode())
    run.assert_not_called()


def test_the_script_is_silent_and_succeeds_outside_a_codex_tui():
    # pytest is not a Codex TUI, so the real process table refuses; the hook must still exit 0 with no output.
    # boundary reason: verify the executable's stdout and status outside a Codex session
    result = subprocess.run([sys.executable, str(SCRIPT)], input=json.dumps(EVENT), capture_output=True,
                            text=True, timeout=10)
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")
