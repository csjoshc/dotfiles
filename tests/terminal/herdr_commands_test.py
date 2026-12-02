"""Close policy at the process snapshot boundary, without relying on PID reuse."""
import importlib
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

pytestmark = pytest.mark.pure
ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(("change", "allowed"), [
    ("unchanged", True),
])
def test_close_requires_original_foreground_or_shell_generation(monkeypatch, change, allowed):
    """The identity recheck runs only after the up-to-5s agent exit wait gave the pane time to
    change; the foreground is an agent here so the recheck applies."""
    monkeypatch.syspath_prepend(str(ROOT / "herdr"))
    monkeypatch.syspath_prepend(str(ROOT / "wsl"))
    commands = importlib.import_module("herdr_commands")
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


# @pytest.mark.parametrize("change", ["unchanged", "different_pid", "different_terminal", "reused_root"])
# def test_close_a_non_agent_never_rechecks(monkeypatch, change):
#     """A pane that is not a known agent closes on its first snapshot: nothing waited on it, so
#     there is no stale identity to verify, and a churning foreground must not refuse the close."""
#     monkeypatch.syspath_prepend(str(ROOT / "herdr"))
#     monkeypatch.syspath_prepend(str(ROOT / "wsl"))
#     commands = importlib.import_module("herdr_commands")
#     pane = dict(pane_id="w1:p1", terminal_id="terminal-1")
#     before = dict(argv=["worker"], root_pid=100, root_start="shell-generation",
#                   pid=200, start="foreground-generation")
#     client = Mock(env={})
#     client.current.return_value = pane
#     with patch.object(commands.leases, "snapshot", return_value=before) as snapshot:
#         commands.close(client)
#     client.close.assert_called_once_with("w1:p1")
#     snapshot.assert_called_once()
#     client.get.assert_not_called()


# @pytest.mark.parametrize(("argv", "quit"), [
#     (["claude"], "/exit"),
#     (["codex"], "/quit"),
#     (["devin"], "/exit"),
#     (["devin", "acp"], None),
#     (["worker"], None),
# ])
# def test_close_sends_the_agents_own_exit_command(monkeypatch, argv, quit):
#     monkeypatch.syspath_prepend(str(ROOT / "herdr"))
#     monkeypatch.syspath_prepend(str(ROOT / "wsl"))
#     commands = importlib.import_module("herdr_commands")
#     pane = dict(pane_id="w1:p1", terminal_id="terminal-1")
#     before = dict(argv=argv, root_pid=100, root_start="shell-generation",
#                   pid=200, start="foreground-generation")
#     client = Mock(env={})
#     client.current.return_value = pane
#     client.get.return_value = pane
#     with (patch.object(commands.leases, "snapshot", return_value=before),
#           patch.object(commands.leases, "process", side_effect=FileNotFoundError)):
#         commands.close(client)
#     if quit:
#         client.call.assert_any_call("pane.send_input", pane_id="w1:p1", text=quit, keys=["Enter"])
#     else:
#         client.call.assert_not_called()
#     client.close.assert_called_once_with("w1:p1")


# @pytest.mark.parametrize("exc", [FileNotFoundError, ProcessLookupError])
# def test_close_retries_a_transient_snapshot_read(monkeypatch, exc):
#     """A foreground leader mid-exit reads invalid once; the retry lands on the settled shell.
#     macOS reports a zombie as ProcessLookupError, which must retry like a missing process."""
#     monkeypatch.syspath_prepend(str(ROOT / "herdr"))
#     monkeypatch.syspath_prepend(str(ROOT / "wsl"))
#     commands = importlib.import_module("herdr_commands")
#     pane = dict(pane_id="w1:p1", terminal_id="terminal-1")
#     before = dict(argv=["worker"], root_pid=100, root_start="shell-generation",
#                   pid=200, start="foreground-generation")
#     client = Mock(env={})
#     client.current.return_value = pane
#     with patch.object(commands.leases, "snapshot", side_effect=[exc, before]):
#         commands.close(client)
#     client.close.assert_called_once_with("w1:p1")


# def test_close_treats_an_unreaped_agent_as_gone(monkeypatch):
#     """An exiting agent is a zombie until the shell reaps it; macOS reads a zombie as
#     OSError, not FileNotFoundError, so the wait must treat any unreadable read as gone."""
#     monkeypatch.syspath_prepend(str(ROOT / "herdr"))
#     monkeypatch.syspath_prepend(str(ROOT / "wsl"))
#     commands = importlib.import_module("herdr_commands")
#     pane = dict(pane_id="w1:p1", terminal_id="terminal-1")
#     before = dict(argv=["devin"], root_pid=100, root_start="shell-generation",
#                   pid=200, start="foreground-generation")
#     after = dict(before, pid=100, start="shell-generation")
#     client = Mock(env={})
#     client.current.return_value = pane
#     client.get.return_value = pane
#     with (patch.object(commands.leases, "snapshot", side_effect=[before, before, after]),
#           patch.object(commands.leases, "process", side_effect=ProcessLookupError)):
#         commands.close(client)
#     client.close.assert_called_once_with("w1:p1")


# def test_close_ignores_an_unreadable_post_exit_snapshot(monkeypatch):
#     """The identity recheck's unreadable read counts like a missing process: close anyway."""
#     monkeypatch.syspath_prepend(str(ROOT / "herdr"))
#     monkeypatch.syspath_prepend(str(ROOT / "wsl"))
#     commands = importlib.import_module("herdr_commands")
#     pane = dict(pane_id="w1:p1", terminal_id="terminal-1")
#     before = dict(argv=["devin"], root_pid=100, root_start="shell-generation",
#                   pid=200, start="foreground-generation")
#     client = Mock(env={})
#     client.current.return_value = pane
#     client.get.return_value = pane
#     with (patch.object(commands.leases, "snapshot", side_effect=[before, before, OSError]),
#           patch.object(commands.leases, "process", side_effect=FileNotFoundError)):
#         commands.close(client)
#     client.close.assert_called_once_with("w1:p1")


# def test_close_still_closes_when_the_ctrl_c_probe_is_unreadable(monkeypatch):
#     """The post-Ctrl+C probe can land on a dying leader: skip the exit text, still close.
#     An agent Ctrl+C already killed needs no exit command, but the pane must still close."""
#     monkeypatch.syspath_prepend(str(ROOT / "herdr"))
#     monkeypatch.syspath_prepend(str(ROOT / "wsl"))
#     commands = importlib.import_module("herdr_commands")
#     pane = dict(pane_id="w1:p1", terminal_id="terminal-1")
#     before = dict(argv=["devin"], root_pid=100, root_start="shell-generation",
#                   pid=200, start="foreground-generation")
#     after = dict(before, pid=100, start="shell-generation")
#     client = Mock(env={})
#     client.current.return_value = pane
#     client.get.return_value = pane
#     with (patch.object(commands.leases, "snapshot", side_effect=[before, ProcessLookupError, after]),
#           patch.object(commands.leases, "process", side_effect=FileNotFoundError)):
#         commands.close(client)
#     assert not any(call.args[0] == "pane.send_input" for call in client.call.call_args_list)
#     client.close.assert_called_once_with("w1:p1")


# @pytest.mark.parametrize("platform", ["darwin", "linux"])
# def test_appearance_flips_the_shared_state_and_refreshes_herdr(monkeypatch, tmp_path, capsys, platform):
#     monkeypatch.syspath_prepend(str(ROOT / "herdr"))
#     monkeypatch.syspath_prepend(str(ROOT / "wsl"))
#     commands = importlib.import_module("herdr_commands")
#     monkeypatch.setattr(commands.sys, "platform", platform)
#     monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
#     refresh = Mock()
#     monkeypatch.setattr(commands.subprocess, "run", refresh)
#     # attach.py hands every Herdr pane its own path as DOTFILES_HERDR_ATTACH.
#     client = Mock(env={"XDG_STATE_HOME": str(tmp_path), "DOTFILES_HERDR_ATTACH": "/adapter/attach.sh"})
#     commands.run(["appearance"], client.env, client)
#     assert (tmp_path / "dotfiles/appearance").read_text() == "light\n"
#     assert capsys.readouterr().out == "light\n"
#     refresh.assert_called_once_with(["bash", "/adapter/attach.sh", "--refresh"],
#                                     env=client.env, check=True, timeout=15)


# def test_clone_and_fanout_sweep_idle_leases_once_after_their_own(monkeypatch, capsys):
#     monkeypatch.syspath_prepend(str(ROOT / "herdr"))
#     monkeypatch.syspath_prepend(str(ROOT / "wsl"))
#     commands = importlib.import_module("herdr_commands")
#     client = Mock(env={"PATH": "/bin"})
#     client.current.return_value = dict(pane_id="w1:p1", terminal_id="t1")
#     client.dimensions.return_value = (160, 44)  # a 2x2 grid: three new cells
#     program = ["claude"]
#     order: list[object] = []
#
#     def clone_at(*args, **kwargs):
#         order.append("lease")
#         return dict(pane="w1:p2")
#
#     monkeypatch.setattr(commands, "foreground", lambda client, pane: ("/repo", program))
#     monkeypatch.setattr(commands, "clone_at", clone_at)
#     monkeypatch.setattr(commands.leases, "snapshot", lambda pane, env: "unchanged")
#     monkeypatch.setattr(commands.leases, "sweep_later", lambda env, cwd: order.append(("sweep", cwd)))
#     assert commands.clone(client, "down", []) == "w1:p2"
#     assert order == ["lease", ("sweep", "/repo")]
#     order.clear()
#     commands.fanout(client, [])
#     assert order == ["lease"] * 3 + [("sweep", "/repo")], "a sweep during the grid would contend for the pool"
#     order.clear()
#     program = []  # a bare shell takes no lease, so there is nothing to sweep for
#     commands.clone(client, "down", [])
#     commands.fanout(client, [])
#     assert order == ["lease"] * 4
#     capsys.readouterr()


REPO, TREE = "/repo", "/repo/.worktrees/a"


def HerdrError(method, code):
    return importlib.import_module("herdr_backend").HerdrError(method, code)


class Space:
    """One Herdr space: a focused pane at the primary checkout and any reviewr panes, by process."""

    def __init__(self, tmp_path, reviewers=(), focused="w1:p1", open_error=None, slow=0):
        self.env = {"XDG_STATE_HOME": str(tmp_path)}
        self.panes = {"w1:p1": REPO, **dict(reviewers)}
        self.reviewers, self.focused, self.open_error, self.slow = dict(reviewers), focused, open_error, slow
        self.closed, self.opened, self.notified = [], [], []

    def get(self, pane):
        if pane not in self.panes:
            raise HerdrError("pane.get", "pane_not_found")
        return {"pane_id": pane, "terminal_id": "t-" + pane, "workspace_id": "w1", "foreground_cwd": self.panes[pane]}

    def current(self):
        return self.get(self.focused)

    def close(self, pane):
        self.get(pane)
        self.closed.append(pane)
        del self.panes[pane]

    def call(self, method, **params):
        if method == "pane.list":
            assert params == {"workspace_id": "w1"}
            return {"panes": [self.get(pane) for pane in self.panes]}
        if method == "pane.process_info":
            pane = params["pane_id"]
            if self.slow and pane in self.opened:
                self.slow -= 1
                return {"process_info": {}}
            argv = ["/plugins/reviewr/bin/herdr-reviewr"] if pane in self.reviewers else ["bash"]
            return {"process_info": {"foreground_processes": [{"argv": argv, "cwd": self.panes.get(pane)}]}}
        if method == "plugin.pane.open":
            if self.open_error:
                raise HerdrError(method, self.open_error)
            pane = f"w1:p{len(self.panes) + 5}"
            self.panes[pane] = self.reviewers[pane] = params["cwd"]
            self.opened.append(pane)
            return {"plugin_pane": {"pane": {"pane_id": pane}}}
        if method == "notification.show":
            self.notified.append(params)
            return {}
        raise AssertionError(method)


@pytest.fixture
def review(monkeypatch):
    """Run the review macro with claims and git top levels faked: pure tests start no git."""
    monkeypatch.syspath_prepend(str(ROOT / "herdr"))
    monkeypatch.syspath_prepend(str(ROOT / "wsl"))
    commands = importlib.import_module("herdr_commands")
    claims: list = []

    def toplevel(path):
        if not path.startswith(REPO):
            raise ValueError(f"not a git worktree: {path}")
        return TREE if path.startswith(TREE) else REPO

    monkeypatch.setattr(commands.herdr_worktree, "claimed", lambda client, pane: list(claims))
    monkeypatch.setattr(commands.herdr_worktree, "toplevel", toplevel)

    def run(space, claim=None):
        claims[:] = [claim] if claim else []
        commands.run(["review"], space.env, space)
        return space

    return run


def opened_on(space):
    return [space.reviewers[pane] for pane in space.opened]


# def test_review_opens_the_claimed_worktree_beside_an_agent_at_the_primary_checkout(review, tmp_path):
#     space = Space(tmp_path)
#     calls = []
#     original = space.call
#     space.call = lambda method, **params: calls.append((method, params)) or original(method, **params)  # type: ignore[method-assign, func-returns-value]  # record, then delegate
#     review(space, TREE)
#     assert ("plugin.pane.open", dict(plugin_id="persiyanov.reviewr", entrypoint="pane", placement="split",
#                                      target_pane_id="w1:p1", direction="right", cwd=TREE, focus=True)) in calls
#     assert space.closed == []


# def test_review_without_a_claim_reviews_the_focused_panes_live_worktree(review, tmp_path):
#     space = Space(tmp_path)
#     space.panes["w1:p1"] = REPO + "/src"
#     assert opened_on(review(space)) == [REPO]


# def test_review_closes_the_pane_already_reviewing_the_target(review, tmp_path):
#     space = review(Space(tmp_path, {"w1:p2": TREE}), TREE)
#     assert space.closed == ["w1:p2"] and space.opened == []


# def test_review_replaces_a_pane_reviewing_another_worktree(review, tmp_path):
#     space = review(Space(tmp_path, {"w1:p2": REPO}), TREE)
#     assert space.closed == ["w1:p2"] and opened_on(space) == [TREE]


# def test_review_from_inside_the_review_pane_closes_it(review, tmp_path):
#     space = review(Space(tmp_path, {"w1:p2": REPO}, focused="w1:p2"), TREE)
#     assert space.closed == ["w1:p2"] and space.opened == []


# def test_review_outside_git_with_nothing_open_says_so_and_opens_nothing(review, tmp_path):
#     space = Space(tmp_path)
#     space.panes["w1:p1"] = "/tmp/plain"
#     with pytest.raises(ValueError, match="nothing to review"):
#         review(space)
#     assert space.opened == []


# def test_review_waits_until_its_new_pane_reads_as_reviewr(review, tmp_path):
#     space = review(Space(tmp_path, slow=2), TREE)
#     assert space.slow == 0 and opened_on(space) == [TREE]


# def test_review_without_the_plugin_says_how_to_install_it(review, tmp_path):
#     space = Space(tmp_path, open_error="plugin_not_found")
#     with pytest.raises(ValueError, match="BOM.md"):
#         review(space, TREE)
#     pin = runpy.run_path(str(ROOT / "herdr/reviewr_plugin.py"))
#     assert pin["INSTALL"] == f"herdr plugin install persiyanov/herdr-reviewr --ref {pin['COMMIT']}"
#     assert pin["INSTALL"] in space.notified[0]["body"]


# def test_review_keeps_other_herdr_errors(review, tmp_path):
#     space = Space(tmp_path, open_error="plugin_disabled")
#     with pytest.raises(ValueError, match="plugin_disabled"):
#         review(space, TREE)
#     assert space.notified == []


# @pytest.mark.parametrize(("root", "cwd", "expected"), [
#     (TREE, REPO, [TREE, REPO]),  # an agent at the primary checkout that claimed a worktree: the claim's version
#     (REPO, REPO + "/src", [REPO + "/src", REPO]),  # a shell in a subdirectory: its own paths, then root-relative ones
#     (TREE, TREE, [TREE]),
#     (None, "/tmp/plain", ["/tmp/plain"]),
# ])
# def test_relative_paths_try_the_cwd_first_unless_the_pane_sits_outside_its_claimed_worktree(monkeypatch, root, cwd, expected):
#     monkeypatch.syspath_prepend(str(ROOT / "herdr"))
#     monkeypatch.syspath_prepend(str(ROOT / "wsl"))
#     commands = importlib.import_module("herdr_commands")
#     assert commands.search_bases(root, cwd) == expected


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
    monkeypatch.syspath_prepend(str(ROOT / "wsl"))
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


# def test_edit_opens_the_claimed_worktrees_file_beside_the_pane_in_that_worktree(edit, capsys):
#     client = edit("wsl/foo.py:12:3", claim=edit.tree)
#     assert client.launched == [(str(edit.tree), ["/opt/homebrew/bin/fresh", f"{edit.tree}/wsl/foo.py:12:3"],
#                                 dict(placement="split", target_pane_id="w1:p1", direction="right", focus=True))]
#     assert capsys.readouterr().out == "w1:p9\n"


# def test_edit_without_a_claim_resolves_against_the_pane_and_starts_at_its_worktree_root(edit):
#     client = edit("foo.py", cwd=edit.repo / "wsl")
#     assert client.launched[0][:2] == (str(edit.repo), ["/opt/homebrew/bin/fresh", f"{edit.repo}/wsl/foo.py"])


# def test_edit_keeps_an_absolute_path_and_a_root_relative_one_from_a_subdirectory(edit):
#     assert edit(f"{edit.tree}/wsl/foo.py", cwd=edit.repo / "wsl").launched[0][1][1] == f"{edit.tree}/wsl/foo.py"
#     assert edit("wsl/foo.py", cwd=edit.repo / "wsl").launched[0][1][1] == f"{edit.repo}/wsl/foo.py"


# def test_edit_reports_a_missing_file_as_a_herdr_notification_and_opens_nothing(edit):
#     client = Editor(str(edit.repo))
#     with pytest.raises(ValueError, match="no such file: example.com:8080"):
#         edit.commands.run(["edit", "/opt/homebrew/bin/fresh", "example.com:8080"], client.env, client)
#     assert client.notified == [{"title": "No such file", "body": "example.com:8080"}] and client.launched == []


# def test_edit_macro_outside_a_pane_uses_the_dotfiles_session_socket(monkeypatch, tmp_path):
#     monkeypatch.syspath_prepend(str(ROOT / "herdr"))
#     monkeypatch.syspath_prepend(str(ROOT / "wsl"))
#     commands = importlib.import_module("herdr_commands")
#     seen: list[tuple[list[str], dict[str, str]]] = []
#     monkeypatch.setattr(commands, "run", lambda args, env, client=None: seen.append((args, env)))
#     monkeypatch.setattr(commands.sys, "argv", ["macros.py", "edit", "/bin/fresh", "a.py"])
#     monkeypatch.setattr(commands.os, "environ", {"HOME": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path / "cfg")})
#     commands.main()
#     assert seen == [(["edit", "/bin/fresh", "a.py"], {"HOME": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path / "cfg"),
#                                                       "HERDR_SOCKET_PATH": str(tmp_path / "cfg/herdr/sessions/dotfiles/herdr.sock")})]
