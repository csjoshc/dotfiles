"""Close policy at the process snapshot boundary, without relying on PID reuse."""
import importlib
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

pytestmark = pytest.mark.pure
ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(("change", "allowed"), [
    ("unchanged", True),
    ("shell_return", True),
    ("reused_foreground_pid", False),
    ("reused_shell_pid", False),
    ("reused_root", False),
    ("different_pid", False),
    ("different_terminal", False),
])
def test_close_requires_original_foreground_or_shell_generation(monkeypatch, change, allowed):
    monkeypatch.syspath_prepend(str(ROOT / "wsl"))
    commands = importlib.import_module("herdr_commands")
    pane = dict(pane_id="w1:p1", terminal_id="terminal-1")
    before = dict(argv=["worker"], root_pid=100, root_start="shell-generation",
                  pid=200, start="foreground-generation")
    after = dict(before)
    if change == "shell_return":
        after.update(pid=100, start="shell-generation")
    elif change == "reused_foreground_pid":
        after["start"] = "replacement-generation"
    elif change == "reused_shell_pid":
        after.update(pid=100, start="replacement-generation")
    elif change == "reused_root":
        after.update(pid=100, start="replacement-generation", root_start="replacement-generation")
    elif change == "different_pid":
        after["pid"] = 300
    current = dict(pane, terminal_id="replacement") if change == "different_terminal" else pane
    client = Mock(env={})
    client.current.return_value = pane
    client.get.return_value = current
    with patch.object(commands.leases, "snapshot", side_effect=[before, after]):
        if allowed:
            commands.close(client)
        else:
            with pytest.raises(ValueError, match="changed while closing"):
                commands.close(client)
    if allowed:
        client.close.assert_called_once_with("w1:p1")
    else:
        client.close.assert_not_called()


def browser_client(monkeypatch, path):
    monkeypatch.syspath_prepend(str(ROOT / "wsl"))
    commands = importlib.import_module("herdr_commands")
    client = Mock(env={"PATH": str(path), "HERDR_SOCKET_PATH": "/tmp/herdr.sock", "HERDR_ACTIVE_PANE_ID": "w1:p2"})
    client.current.return_value = dict(pane_id="w1:p2", tab_id="w1:t1", workspace_id="w1", foreground_cwd=str(path))
    return commands, client


def test_browser_without_terminal_browser_names_the_cask_and_exits_nonzero(monkeypatch, tmp_path, capsys):
    commands, client = browser_client(monkeypatch, tmp_path)
    monkeypatch.setattr(commands, "Client", lambda env: client)
    monkeypatch.setattr(commands.sys, "argv", ["macros.py", "browser"])
    with patch.object(commands.subprocess, "run") as run, pytest.raises(SystemExit) as exited:
        commands.main()
    assert exited.value.code == 1
    error = capsys.readouterr().err
    assert "terminal-browser is not installed" in error and 'Brewfile cask "terminal-browser"' in error
    run.assert_not_called()


def test_browser_splits_beside_the_invoking_pane_through_terminal_browsers_herdr_adapter(monkeypatch, tmp_path):
    commands, client = browser_client(monkeypatch, tmp_path)
    binary = tmp_path / "terminal-browser"
    binary.write_text("")
    binary.chmod(0o700)
    with patch.object(commands.subprocess, "run") as run:
        commands.run(["browser"], client.env, client)
    argv, = run.call_args.args
    options = run.call_args.kwargs
    assert argv == [str(binary), "open", "--split", "right"]
    # Its adapter reads the invoking pane from HERDR_PANE_ID/HERDR_TAB_ID, which a key command lacks.
    assert {key: options["env"][key] for key in ("HERDR_PANE_ID", "HERDR_TAB_ID", "HERDR_WORKSPACE_ID")} == {
        "HERDR_PANE_ID": "w1:p2", "HERDR_TAB_ID": "w1:t1", "HERDR_WORKSPACE_ID": "w1"}
    assert options["cwd"] == str(tmp_path) and options["check"] is True
def test_review_toggles_the_installed_plugin_pane(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "wsl"))
    commands = importlib.import_module("herdr_commands")
    client = Mock(env={})
    commands.run(["review"], {}, client)
    client.call.assert_called_once_with("plugin.action.invoke", plugin_id="persiyanov.reviewr", action_id="toggle")


def test_review_without_the_plugin_says_how_to_install_it(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "wsl"))
    commands = importlib.import_module("herdr_commands")
    client = Mock(env={})
    client.call.side_effect = [importlib.import_module("herdr_backend").HerdrError("plugin.action.invoke", "plugin_not_found"),
                               {"shown": True}]
    with pytest.raises(ValueError, match="BOM.md"):
        commands.run(["review"], {}, client)
    method, params = client.call.call_args.args[0], client.call.call_args.kwargs
    assert method == "notification.show" and "BOM.md" in params["body"]


def test_review_keeps_other_herdr_errors(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "wsl"))
    commands = importlib.import_module("herdr_commands")
    client = Mock(env={})
    client.call.side_effect = importlib.import_module("herdr_backend").HerdrError("plugin.action.invoke", "plugin_disabled")
    with pytest.raises(ValueError, match="plugin_disabled"):
        commands.run(["review"], {}, client)
    assert client.call.call_count == 1
