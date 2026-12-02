"""The $worktree agent-row token: claims, extras, release and stale pruning, against a fake Herdr."""
import importlib
import importlib.util
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.pure
ROOT = Path(__file__).resolve().parents[2]


class FakeClient:
    def __init__(self, env, terminal="terminal-1"):
        self.env, self.identity, self.terminal, self.calls = env, "/sock:1:2:3", terminal, []

    def get(self, pane):
        return {"pane_id": pane, "terminal_id": self.terminal}

    def current(self):
        return self.get(self.env["HERDR_PANE_ID"])

    def call(self, method, **params):
        self.calls.append((method, params))
        return {}

    def shown(self):
        reports = [params for method, params in self.calls if method == "pane.report_metadata"]
        assert all(report["source"] == "dotfiles:worktree" for report in reports)
        return reports[-1]["tokens"]["worktree"]


@pytest.fixture
def module(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(ROOT / "herdr"))
    worktree = importlib.import_module("herdr_worktree")
    # Each path maps to (toplevel, branch); a missing key is a path git rejects.
    repos: dict[str, tuple[str, str]] = {}

    def git(path, *args):
        top, branch = repos.get(str(Path(path).resolve()), (None, None))
        if top is None:
            raise subprocess.CalledProcessError(128, ["git"])
        return {"--show-toplevel": top, "--show-current": branch, "HEAD": "abc1234"}[args[-1]]

    monkeypatch.setattr(worktree, "git", git)
    worktree.repos = repos  # type: ignore[attr-defined]  # the test hands its fake map to the module
    return worktree


@pytest.fixture
def env(tmp_path):
    return {"HERDR_SOCKET_PATH": "/sock", "HERDR_PANE_ID": "w1:p1", "XDG_STATE_HOME": str(tmp_path / "state")}


def tree(module, tmp_path, name, branch):
    path = str(tmp_path / name)
    module.repos[path] = (path, branch)
    return path


def test_a_claim_shows_the_worktree_directory_and_branch_on_the_agent_pane(module, env, tmp_path, capsys):
    client = FakeClient(env)
    path = tree(module, tmp_path, "slot-3", "feat/login")
    module.repos[path + "/src"] = (path, "feat/login")
    assert module.main([path + "/src"], env, client) == 0
    assert client.shown() == "slot-3@feat/login"
    assert client.calls[-1][1]["pane_id"] == "w1:p1"
    assert "slot-3@feat/login" in capsys.readouterr().out


# def test_subagent_claims_count_as_extras_and_a_new_primary_replaces_the_old(module, env, tmp_path):
#     client = FakeClient(env)
#     first, second, helper, other = (tree(module, tmp_path, name, name) for name in ("a", "b", "c", "d"))
#     module.main([first], env, client)
#     module.main(["--extra", helper], env, client)
#     module.main(["--extra", other], env, client)
#     assert client.shown() == "a@a +2"
#     module.main([second], env, client)
#     assert client.shown() == "b@b +2"
#     module.main(["--release", helper], env, client)
#     assert client.shown() == "b@b +1"


# def test_extras_alone_show_the_first_and_keep_their_place_when_a_primary_arrives(module, env, tmp_path):
#     client = FakeClient(env)
#     helper, primary = tree(module, tmp_path, "helper", "h"), tree(module, tmp_path, "main", "m")
#     module.main(["--extra", helper], env, client)
#     assert client.shown() == "helper@h"
#     module.main([primary], env, client)
#     assert client.shown() == "main@m +1"


# def test_clear_removes_the_token_and_its_state(module, env, tmp_path):
#     client = FakeClient(env)
#     module.main([tree(module, tmp_path, "a", "a")], env, client)
#     module.main(["--clear"], env, client)
#     assert client.shown() is None
#     assert not list((tmp_path / "state/dotfiles/herdr/worktrees").iterdir())


# def test_a_removed_worktree_drops_out_on_the_next_report(module, env, tmp_path):
#     client = FakeClient(env)
#     gone, kept = tree(module, tmp_path, "gone", "g"), tree(module, tmp_path, "kept", "k")
#     module.main([gone], env, client)
#     module.main(["--extra", kept], env, client)
#     del module.repos[gone]
#     module.main(["--extra", kept], env, client)
#     assert client.shown() == "kept@k"


# def test_a_path_that_is_not_a_worktree_is_refused_without_reporting(module, env, tmp_path, capsys):
#     client = FakeClient(env)
#     assert module.main([str(tmp_path / "plain")], env, client) == 1
#     assert client.calls == []
#     assert "not a git worktree" in capsys.readouterr().err


# def test_outside_herdr_the_helper_is_a_silent_no_op(module, tmp_path, capsys):
#     with patch.object(module, "Client", side_effect=AssertionError("no Herdr call")):
#         assert module.main([str(tmp_path / "anything")], {"XDG_STATE_HOME": str(tmp_path)}) == 0
#     assert capsys.readouterr() == ("", "")


# def test_a_reissued_pane_id_on_another_terminal_starts_without_the_old_claims(module, env, tmp_path):
#     old, new = FakeClient(env), FakeClient(env, terminal="terminal-2")
#     module.main([tree(module, tmp_path, "a", "a")], env, old)
#     module.main(["--extra", tree(module, tmp_path, "b", "b")], env, new)
#     assert new.shown() == "b@b"


# def test_claimed_reads_the_live_claims_in_label_order_without_reporting(module, env, tmp_path):
#     client = FakeClient(env)
#     gone, kept = tree(module, tmp_path, "gone", "g"), tree(module, tmp_path, "kept", "k")
#     module.main(["--extra", kept], env, client)
#     module.main([gone], env, client)
#     calls = len(client.calls)
#     assert module.claimed(client, client.current()) == [gone, kept]
#     del module.repos[gone]
#     assert module.claimed(client, client.current()) == [kept]
#     assert module.claimed(client, {"pane_id": "w1:p1", "terminal_id": "terminal-2"}) == []
#     assert len(client.calls) == calls


# def test_a_long_label_keeps_its_extra_count_inside_herdrs_80_character_limit(module, env, tmp_path):
#     client = FakeClient(env)
#     module.main([tree(module, tmp_path, "x" * 60, "y" * 40)], env, client)
#     module.main(["--extra", tree(module, tmp_path, "b", "b")], env, client)
#     assert len(client.shown()) == 80 and client.shown().endswith("y +1")


# def test_clone_labels_the_new_pane_with_its_leased_worktree(module, env, tmp_path, monkeypatch):
#     monkeypatch.syspath_prepend(str(ROOT / "wsl"))
#     commands = importlib.import_module("herdr_commands")
#     client = FakeClient(env)
#     lease = tree(module, tmp_path, "slot-1", "feat/x")
#     with patch.object(commands.leases, "clone", return_value={"pane": "w1:p9", "lease": lease}):
#         commands.clone_at(client, "w1:p1", "w1:p1", "right", 50, ["codex"], str(tmp_path))
#     assert client.calls[-1][1]["pane_id"] == "w1:p9"
#     assert client.shown() == "slot-1@feat/x"


# def test_a_failed_label_never_fails_the_clone_it_decorates(module, env, tmp_path, capsys, monkeypatch):
#     monkeypatch.syspath_prepend(str(ROOT / "wsl"))
#     commands = importlib.import_module("herdr_commands")
#     client = FakeClient(env)
#     receipt = {"pane": "w1:p9", "lease": str(tmp_path / "vanished")}
#     with patch.object(commands.leases, "clone", return_value=receipt):
#         assert commands.clone_at(client, "w1:p1", "w1:p1", "right", 50, ["codex"], str(tmp_path)) == receipt
#     assert client.calls == []
#     assert "w1:p9" in capsys.readouterr().err


# @pytest.mark.parametrize(("mode", "table"), [("dark", "catppuccin_mocha"), ("light", "catppuccin_latte")])
# def test_agent_rows_show_the_worktree_in_the_prompts_branch_colour(mode, table):
#     spec = importlib.util.spec_from_file_location("herdr_config", ROOT / "wezterm/herdr/config.py")
#     assert spec and spec.loader
#     config = importlib.util.module_from_spec(spec)
#     spec.loader.exec_module(config)
#     rows = tomllib.loads(config.render(mode))["ui"]["sidebar"]["agents"]["rows"]
#     palette = json.loads((ROOT / "theme/palette.json").read_text())
#     assert rows[:2] == [["state_icon", "machine", "workspace", "tab"], ["agent"]]
#     assert rows[2] == [{"token": "$worktree", "fg": palette[table]["mauve"]}]
