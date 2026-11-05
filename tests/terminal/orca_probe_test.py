import importlib.util
import os
from copy import deepcopy
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "orca_probe", Path(__file__).resolve().parent / "platforms/orca_probe.py"
)
assert SPEC is not None and SPEC.loader is not None
probe = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(probe)


@pytest.mark.pure
def test_cli_requires_explicit_scratch_before_starting_a_runtime(monkeypatch, capsys):
    monkeypatch.setenv("PATH", "")
    for args, code in [(["--help"], 0), ([], 2)]:
        monkeypatch.setattr("sys.argv", ["orca-probe", *args])
        with pytest.raises(SystemExit) as exit_info:
            probe.main()
        assert exit_info.value.code == code
        output = capsys.readouterr()
        assert "--scratch" in (output.out if code == 0 else output.err)


@pytest.mark.pure
def test_environment_isolates_agent_and_runtime_configuration(tmp_path, monkeypatch):
    inherited = {
        "HOME": str(tmp_path / "real-home"),
        "PATH": "/untrusted/bin",
        "OPENAI_API_KEY": "fixture-not-a-key",
        "NODE_OPTIONS": "--require /untrusted/inject.js",
        "BASH_ENV": "/untrusted/startup.sh",
        "CODEX_HOME": "/untrusted/codex",
        "ORCA_USER_DATA_PATH": "/untrusted/orca",
        "ORCA_ENVIRONMENT": "production",
        "TMUX": "/untrusted/tmux",
        "WEZTERM_PANE": "9",
    }
    for name, value in inherited.items():
        monkeypatch.setenv(name, value)

    root = tmp_path / "probe"
    root.mkdir()
    env = probe.isolated_environment(root)

    assert env["HOME"] == str(root / "home")
    assert env["ORCA_USER_DATA_PATH"] == str(root / "data")
    assert env["ORCA_SERVE_USER_DATA_PATH"] == str(root / "data")
    assert env["CODEX_HOME"] == str(root / "home/.codex")
    assert env["CLAUDE_CONFIG_DIR"] == str(root / "home/.claude")
    assert env["PI_CODING_AGENT_DIR"] == str(root / "home/.omp/agent")
    assert env["XDG_CONFIG_HOME"] == str(root / "home/.config")
    assert env["ZDOTDIR"] == str(root / "home")
    assert env["PATH"] == "/usr/bin:/bin:/usr/sbin:/sbin"
    assert env["SHELL"] == "/bin/sh"
    assert env["GIT_CONFIG_GLOBAL"] == os.devnull
    assert env["GIT_CONFIG_SYSTEM"] == os.devnull
    assert not set(env) & {
        "OPENAI_API_KEY", "NODE_OPTIONS", "BASH_ENV", "ORCA_ENVIRONMENT", "TMUX", "WEZTERM_PANE"
    }
    assert (root / "home").is_dir()
    assert (root / "data").is_dir()


@pytest.mark.pure
def test_readiness_requires_a_live_local_runtime_and_loaded_graph():
    ready = {
        "target": {"kind": "local"},
        "app": {"running": True},
        "runtime": {"state": "ready", "reachable": True, "runtimeId": "fixture-runtime"},
        "graph": {"state": "ready"},
    }
    assert probe.runtime_ready(ready) is True
    offline = {
        "target": {"kind": "local"},
        "app": {"running": False, "pid": None},
        "runtime": {"state": "not_running", "reachable": False, "runtimeId": None},
        "graph": {"state": "not_running"},
    }
    assert probe.runtime_ready(offline) is False
    for section, field, value in [
        ("target", "kind", "remote"),
        ("app", "running", False),
        ("runtime", "reachable", False),
        ("runtime", "runtimeId", None),
        ("graph", "state", "loading"),
    ]:
        unavailable = deepcopy(ready)
        unavailable[section][field] = value
        assert probe.runtime_ready(unavailable) is False


@pytest.mark.pure
def test_hook_evidence_requires_disabled_isolated_and_healthy_configuration(tmp_path):
    status = {
        "enabled": False,
        "settingsPath": str(tmp_path / "data/profiles/local-default/profile-state.db"),
        "statuses": [{"agent": "claude", "state": "not_installed",
                      "configPath": str(tmp_path / "home/.claude/settings.json")}],
    }
    assert probe.hooks_disabled(status, tmp_path) is True
    for changed in [
        {"enabled": True},
        {"settingsPath": str(tmp_path.parent / "real-profile.db")},
        {"statuses": None},
        {"statuses": [{"state": "error", "configPath": ""}]},
        {"statuses": [{"state": "not_installed", "configPath": "/outside/settings.json"}]},
    ]:
        assert probe.hooks_disabled(status | changed, tmp_path) is False
    offline = status | {"statuses": [{"state": "error", "configPath": ""}]}
    assert probe.hooks_disabled(offline, tmp_path, allow_errors=True) is True


@pytest.mark.pure
def test_terminal_evidence_requires_output_not_an_echoed_command(tmp_path):
    terminal = {"handle": "term_fixture", "status": "running", "source": "stream",
                "tail": ["printf marker; pwd", "marker", str(tmp_path)]}
    assert probe.terminal_output_matches(terminal, "term_fixture", "marker", tmp_path) is True
    for changed in [
        {"handle": "term_other"},
        {"status": "exited"},
        {"tail": ["printf marker; pwd"]},
        {"tail": ["marker", "/wrong/cwd"]},
        {"tail": ["marker", "unrelated output", str(tmp_path)]},
    ]:
        assert probe.terminal_output_matches(
            terminal | changed, "term_fixture", "marker", tmp_path
        ) is False


@pytest.mark.pure
def test_terminal_evidence_checks_git_branch_and_worktree_file_contents(tmp_path):
    terminal = {"handle": "term_child", "status": "running", "source": "stream",
                "tail": ["marker", str(tmp_path), "probe-child", "child"]}
    assert probe.terminal_output_matches(
        terminal, "term_child", "marker", tmp_path, "probe-child", "child"
    ) is True
    for tail in [
        ["marker", str(tmp_path)],
        ["marker", str(tmp_path), "probe-source", "child"],
        ["marker", str(tmp_path), "probe-child", "source"],
    ]:
        assert probe.terminal_output_matches(
            terminal | {"tail": tail}, "term_child", "marker", tmp_path, "probe-child", "child"
        ) is False


@pytest.mark.pure
def test_workspace_binding_must_match_the_external_worktree_not_just_the_process(tmp_path):
    expected = {"id": "repo::child", "path": str(tmp_path / "child"), "branch": "refs/heads/probe-child"}
    direct = {"executionHostId": "local", "worktreeId": "repo::child",
              "worktreePath": str(tmp_path / "child"), "branch": "refs/heads/probe-child"}
    assert probe.worktree_context_errors(direct, expected) == []
    source_bound = direct | {
        "worktreeId": "repo::source", "worktreePath": str(tmp_path / "source"),
        "branch": "refs/heads/probe-source",
    }
    assert probe.worktree_context_errors(source_bound, expected) == ["worktreeId", "worktreePath", "branch"]
    assert probe.worktree_context_errors(direct | {"executionHostId": "remote"}, expected) == ["executionHostId"]
    assert probe.worktree_context_errors({}, expected) == [
        "executionHostId", "worktreeId", "worktreePath", "branch"
    ]
