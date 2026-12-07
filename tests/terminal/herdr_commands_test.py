"""Close policy at the process snapshot boundary, without relying on PID reuse."""
import importlib
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

pytestmark = pytest.mark.pure
ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def close_commands(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "herdr"))
    monkeypatch.syspath_prepend(str(ROOT / "herdr"))
    commands = importlib.import_module("herdr_commands")
    monkeypatch.setattr(commands, "time", SimpleNamespace(sleep=Mock(), monotonic=time.monotonic))
    return commands


@pytest.mark.parametrize(("change", "allowed"), [
    ("unchanged", True),
    ("shell_return", True),
    ("reused_foreground_pid", False),
    ("reused_shell_pid", False),
    ("reused_root", False),
    ("different_pid", False),
    ("different_terminal", False),
])
def test_close_requires_original_foreground_or_shell_generation(close_commands, change, allowed):
    """The identity recheck runs only after the up-to-5s agent exit wait gave the pane time to
    change; the foreground is an agent here so the recheck applies."""
    commands = close_commands
    pane = dict(pane_id="w1:p1", terminal_id="terminal-1")
    before = dict(argv=["claude"], root_pid=100, root_start="shell-generation",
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
    with (patch.object(commands.leases, "snapshot", side_effect=[before, before, after]),
          patch.object(commands.leases, "process", side_effect=FileNotFoundError)):
        if allowed:
            commands.close(client)
        else:
            with pytest.raises(ValueError, match="changed while closing"):
                commands.close(client)
    if allowed:
        client.close.assert_called_once_with("w1:p1")
    else:
        client.close.assert_not_called()


@pytest.mark.parametrize("change", ["unchanged", "different_pid", "different_terminal", "reused_root"])
def test_close_a_non_agent_never_rechecks(close_commands, change):
    """A pane that is not a known agent closes on its first snapshot: nothing waited on it, so
    there is no stale identity to verify, and a churning foreground must not refuse the close."""
    commands = close_commands
    pane = dict(pane_id="w1:p1", terminal_id="terminal-1")
    before = dict(argv=["worker"], root_pid=100, root_start="shell-generation",
                  pid=200, start="foreground-generation")
    client = Mock(env={})
    client.current.return_value = pane
    with patch.object(commands.leases, "snapshot", return_value=before) as snapshot:
        commands.close(client)
    client.close.assert_called_once_with("w1:p1")
    snapshot.assert_called_once()
    client.get.assert_not_called()


@pytest.mark.parametrize(("argv", "quit"), [
    (["claude"], "/exit"),
    (["codex"], "/quit"),
    (["devin"], "/exit"),
    (["devin", "acp"], None),
    (["worker"], None),
])
def test_close_sends_the_agents_own_exit_command(close_commands, argv, quit):
    commands = close_commands
    pane = dict(pane_id="w1:p1", terminal_id="terminal-1")
    before = dict(argv=argv, root_pid=100, root_start="shell-generation",
                  pid=200, start="foreground-generation")
    client = Mock(env={})
    client.current.return_value = pane
    client.get.return_value = pane
    with (patch.object(commands.leases, "snapshot", return_value=before),
          patch.object(commands.leases, "process", side_effect=FileNotFoundError)):
        commands.close(client)
    if quit:
        client.call.assert_any_call("pane.send_input", pane_id="w1:p1", text=quit, keys=["Enter"])
    else:
        client.call.assert_not_called()
    client.close.assert_called_once_with("w1:p1")


@pytest.mark.parametrize("exc", [FileNotFoundError, ProcessLookupError])
def test_close_retries_a_transient_snapshot_read(close_commands, exc):
    """A foreground leader mid-exit reads invalid once; the retry lands on the settled shell.
    macOS reports a zombie as ProcessLookupError, which must retry like a missing process."""
    commands = close_commands
    pane = dict(pane_id="w1:p1", terminal_id="terminal-1")
    before = dict(argv=["worker"], root_pid=100, root_start="shell-generation",
                  pid=200, start="foreground-generation")
    client = Mock(env={})
    client.current.return_value = pane
    with patch.object(commands.leases, "snapshot", side_effect=[exc, before]):
        commands.close(client)
    client.close.assert_called_once_with("w1:p1")


def test_close_treats_an_unreaped_agent_as_gone(close_commands):
    """An exiting agent is a zombie until the shell reaps it; macOS reads a zombie as
    OSError, not FileNotFoundError, so the wait must treat any unreadable read as gone."""
    commands = close_commands
    pane = dict(pane_id="w1:p1", terminal_id="terminal-1")
    before = dict(argv=["devin"], root_pid=100, root_start="shell-generation",
                  pid=200, start="foreground-generation")
    after = dict(before, pid=100, start="shell-generation")
    client = Mock(env={})
    client.current.return_value = pane
    client.get.return_value = pane
    with (patch.object(commands.leases, "snapshot", side_effect=[before, before, after]),
          patch.object(commands.leases, "process", side_effect=ProcessLookupError)):
        commands.close(client)
    client.close.assert_called_once_with("w1:p1")


def test_close_ignores_an_unreadable_post_exit_snapshot(close_commands):
    """The identity recheck's unreadable read counts like a missing process: close anyway."""
    commands = close_commands
    pane = dict(pane_id="w1:p1", terminal_id="terminal-1")
    before = dict(argv=["devin"], root_pid=100, root_start="shell-generation",
                  pid=200, start="foreground-generation")
    client = Mock(env={})
    client.current.return_value = pane
    client.get.return_value = pane
    with (patch.object(commands.leases, "snapshot", side_effect=[before, before, OSError]),
          patch.object(commands.leases, "process", side_effect=FileNotFoundError)):
        commands.close(client)
    client.close.assert_called_once_with("w1:p1")


def test_close_still_closes_when_the_ctrl_c_probe_is_unreadable(close_commands):
    """The post-Ctrl+C probe can land on a dying leader: skip the exit text, still close.
    An agent Ctrl+C already killed needs no exit command, but the pane must still close."""
    commands = close_commands
    pane = dict(pane_id="w1:p1", terminal_id="terminal-1")
    before = dict(argv=["devin"], root_pid=100, root_start="shell-generation",
                  pid=200, start="foreground-generation")
    after = dict(before, pid=100, start="shell-generation")
    client = Mock(env={})
    client.current.return_value = pane
    client.get.return_value = pane
    with (patch.object(commands.leases, "snapshot", side_effect=[before, ProcessLookupError, after]),
          patch.object(commands.leases, "process", side_effect=FileNotFoundError)):
        commands.close(client)
    assert not any(call.args[0] == "pane.send_input" for call in client.call.call_args_list)
    client.close.assert_called_once_with("w1:p1")


@pytest.mark.parametrize("platform", ["darwin", "linux"])
def test_appearance_flips_the_shared_state_and_refreshes_herdr(monkeypatch, tmp_path, capsys, platform):
    monkeypatch.syspath_prepend(str(ROOT / "herdr"))
    monkeypatch.syspath_prepend(str(ROOT / "lib"))
    monkeypatch.syspath_prepend(str(ROOT / "herdr"))
    commands = importlib.import_module("herdr_commands")
    monkeypatch.setattr(commands.sys, "platform", platform)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    refresh = Mock()
    monkeypatch.setattr(commands.subprocess, "run", refresh)
    # attach.py hands every Herdr pane its own path as DOTFILES_HERDR_ATTACH.
    client = Mock(env={"XDG_STATE_HOME": str(tmp_path), "DOTFILES_HERDR_ATTACH": "/adapter/attach.sh"})
    commands.run(["appearance"], client.env, client)
    assert (tmp_path / "dotfiles/appearance").read_text() == "light\n"
    assert capsys.readouterr().out == "light\n"
    refresh.assert_called_once_with(["bash", "/adapter/attach.sh", "--refresh"],
                                    env=client.env, check=True, timeout=15)


def test_clone_and_fanout_sweep_idle_leases_once_after_their_own(monkeypatch, capsys):
    monkeypatch.syspath_prepend(str(ROOT / "herdr"))
    monkeypatch.syspath_prepend(str(ROOT / "herdr"))
    commands = importlib.import_module("herdr_commands")
    client = Mock(env={"PATH": "/bin"})
    client.current.return_value = dict(pane_id="w1:p1", terminal_id="t1")
    client.dimensions.return_value = (160, 44)  # a 2x2 grid: three new cells
    program = ["claude"]
    order: list[object] = []

    def clone_at(*args, **kwargs):
        order.append("lease")
        return dict(pane="w1:p2")

    monkeypatch.setattr(commands, "foreground", lambda client, pane: ("/repo", program))
    monkeypatch.setattr(commands, "clone_at", clone_at)
    monkeypatch.setattr(commands.leases, "snapshot", lambda pane, env: "unchanged")
    monkeypatch.setattr(commands.leases, "sweep_later", lambda env, cwd: order.append(("sweep", cwd)))
    assert commands.clone(client, "down", []) == "w1:p2"
    assert order == ["lease", ("sweep", "/repo")]
    order.clear()
    commands.fanout(client, [])
    assert order == ["lease"] * 3 + [("sweep", "/repo")], "a sweep during the grid would contend for the pool"
    order.clear()
    program = []  # a bare shell takes no lease, so there is nothing to sweep for
    commands.clone(client, "down", [])
    commands.fanout(client, [])
    assert order == ["lease"] * 4
    capsys.readouterr()


REPO, TREE = "/repo", "/repo/.worktrees/a"


@pytest.mark.parametrize(("root", "cwd", "expected"), [
    (TREE, REPO, [TREE, REPO]),  # an agent at the primary checkout that claimed a worktree: the claim's version
    (REPO, REPO + "/src", [REPO + "/src", REPO]),  # a shell in a subdirectory: its own paths, then root-relative ones
    (TREE, TREE, [TREE]),
    (None, "/tmp/plain", ["/tmp/plain"]),
])
def test_relative_paths_try_the_cwd_first_unless_the_pane_sits_outside_its_claimed_worktree(monkeypatch, root, cwd, expected):
    monkeypatch.syspath_prepend(str(ROOT / "herdr"))
    monkeypatch.syspath_prepend(str(ROOT / "herdr"))
    commands = importlib.import_module("herdr_commands")
    assert commands.search_bases(root, cwd) == expected


class Editor:
    """A focused pane whose cwd and claim the edit macro resolves against, recording the launch."""

    def __init__(self, cwd, claim=None):
        self.env, self.pane = {}, {"pane_id": "w1:p1", "terminal_id": "t1", "cwd": cwd}
        self.claim, self.launched, self.notified = claim, [], []

    def current(self):
        return self.pane

    def call(self, method, **params):
        assert method == "notification.show", method
        self.notified.append(params)
        return {}

    def launch(self, cwd, argv, **placement):
        self.launched.append((cwd, argv, placement))
        return "w1:p9"


@pytest.fixture
def edit(monkeypatch, tmp_path):
    """The edit macro over a real primary checkout and worktree layout, with git top levels faked."""
    monkeypatch.syspath_prepend(str(ROOT / "herdr"))
    monkeypatch.syspath_prepend(str(ROOT / "herdr"))
    commands = importlib.import_module("herdr_commands")
    repo, tree = tmp_path / "repo", tmp_path / "repo/.worktrees/a"
    for base in (repo, tree):
        (base / "wsl").mkdir(parents=True)
        (base / "wsl/foo.py").write_text(base.name)
    monkeypatch.setattr(commands.herdr_worktree, "claimed", lambda client, pane: [client.claim] if client.claim else [])
    monkeypatch.setattr(commands.herdr_worktree, "toplevel",
                        lambda path: str(tree) if path.startswith(str(tree)) else str(repo))

    def run(target, cwd=repo, claim=None):
        client = Editor(str(cwd), claim and str(claim))
        commands.run(["edit", "/opt/homebrew/bin/fresh", target], client.env, client)
        return client

    run.repo, run.tree, run.commands = repo, tree, commands  # type: ignore[attr-defined]  # the fixture hands its layout to the tests
    return run


def test_edit_opens_the_claimed_worktrees_file_beside_the_pane_in_that_worktree(edit, capsys):
    client = edit("wsl/foo.py:12:3", claim=edit.tree)
    assert client.launched == [(str(edit.tree), ["/opt/homebrew/bin/fresh", f"{edit.tree}/wsl/foo.py:12:3"],
                                dict(placement="split", target_pane_id="w1:p1", direction="right", focus=True))]
    assert capsys.readouterr().out == "w1:p9\n"


@pytest.mark.parametrize(("target", "path"), [
    pytest.param("foo.py", "repo/wsl/foo.py", id="cwd-relative"),
    pytest.param("wsl/foo.py", "repo/wsl/foo.py", id="worktree-relative"),
    pytest.param(None, "repo/.worktrees/a/wsl/foo.py", id="absolute"),
])
def test_edit_without_a_claim_resolves_from_the_pane_and_launches_in_its_worktree(edit, tmp_path, target, path):
    expected = str(tmp_path / path)
    client = edit(expected if target is None else target, cwd=edit.repo / "wsl")
    assert client.launched[0][:2] == (str(edit.repo), ["/opt/homebrew/bin/fresh", expected])


def test_edit_reports_a_missing_file_as_a_herdr_notification_and_opens_nothing(edit):
    client = Editor(str(edit.repo))
    with pytest.raises(ValueError, match="no such file: example.com:8080"):
        edit.commands.run(["edit", "/opt/homebrew/bin/fresh", "example.com:8080"], client.env, client)
    assert client.notified == [{"title": "No such file", "body": "example.com:8080"}] and client.launched == []


def test_edit_macro_outside_a_pane_uses_the_dotfiles_session_socket(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(ROOT / "herdr"))
    monkeypatch.syspath_prepend(str(ROOT / "herdr"))
    commands = importlib.import_module("herdr_commands")
    seen: list[tuple[list[str], dict[str, str]]] = []
    monkeypatch.setattr(commands, "run", lambda args, env, client=None: seen.append((args, env)))
    monkeypatch.setattr(commands.sys, "argv", ["macros.py", "edit", "/bin/fresh", "a.py"])
    monkeypatch.setattr(commands.os, "environ", {"HOME": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path / "cfg")})
    commands.main()
    assert seen == [(["edit", "/bin/fresh", "a.py"], {"HOME": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path / "cfg"),
                                                      "HERDR_SOCKET_PATH": str(tmp_path / "cfg/herdr/sessions/dotfiles/herdr.sock")})]
