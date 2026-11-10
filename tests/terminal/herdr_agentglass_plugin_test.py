"""The agentglass plugin install bootstrap runs and the drift line dt prints, without Herdr or the network."""
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.pure
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "wezterm/herdr"))
import agentglass_plugin as plugin  # noqa: E402

GITHUB = {"kind": "github", "owner": "BjoernSchotte", "repo": "agentglass-herdr", "resolved_commit": plugin.COMMIT}
COMMAND = f"herdr plugin install BjoernSchotte/agentglass-herdr --ref {plugin.COMMIT}"


@pytest.fixture
def machine(tmp_path, monkeypatch):
    """A HOME with a `herdr` on PATH whose runs are recorded, not started; returns (register, calls)."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    herdr = tmp_path / "bin/herdr"
    herdr.parent.mkdir()
    herdr.touch(mode=0o755)
    monkeypatch.setenv("PATH", f"{herdr.parent}:/usr/bin:/bin")
    calls = []

    def fake_run(argv):
        calls.append(argv)
        return SimpleNamespace(returncode=int(os.environ.get("HERDR_EXIT", "0")))

    monkeypatch.setattr(plugin.subprocess, "run", fake_run)

    def register(source=GITHUB):
        registry = tmp_path / "xdg/herdr/plugins.json"
        registry.parent.mkdir(parents=True, exist_ok=True)
        registry.write_text(json.dumps([{"plugin_id": plugin.PLUGIN, "source": source}]))

    return register, lambda: [" ".join(argv[1:]) for argv in calls if Path(argv[0]) == herdr]


def run(monkeypatch, *args):
    monkeypatch.setattr(plugin.sys, "argv", ["agentglass_plugin.py", *args])
    return plugin.main()


def test_check_is_quiet_at_the_pin(machine, monkeypatch, capsys):
    register, calls = machine
    register()
    assert run(monkeypatch) == 0
    assert capsys.readouterr().out == ""
    assert calls() == []


def test_check_reports_a_missing_plugin_and_never_installs(machine, monkeypatch, capsys):
    _register, calls = machine
    assert run(monkeypatch) == 1
    assert capsys.readouterr().out == f"MISSING agentglass plugin; rerun bootstrap, or run: {COMMAND}\n"
    assert calls() == []


@pytest.mark.parametrize(("source", "said"), [
    ({**GITHUB, "resolved_commit": "0" * 40}, "at " + "0" * 40),
    ({"kind": "local"}, "not a GitHub install"),
])
def test_check_reports_another_commit_as_drift(machine, monkeypatch, capsys, source, said):
    register, _calls = machine
    register(source)
    assert run(monkeypatch) == 1
    assert capsys.readouterr().out == (
        f"DRIFT agentglass plugin is {said}, pinned {plugin.COMMIT}; rerun bootstrap, or run: {COMMAND}\n")


@pytest.mark.parametrize("source", [None, {**GITHUB, "resolved_commit": "0" * 40}])
def test_install_runs_the_pinned_command_unattended_when_missing_or_off_pin(machine, monkeypatch, source):
    register, calls = machine
    if source:
        register(source)
    assert run(monkeypatch, "--install") == 0
    assert calls() == [f"plugin install BjoernSchotte/agentglass-herdr --ref {plugin.COMMIT} --yes"]


def test_install_at_the_pin_runs_nothing(machine, monkeypatch):
    register, calls = machine
    register()
    assert run(monkeypatch, "--install") == 0
    assert calls() == []


def test_install_failure_is_the_exit_status(machine, monkeypatch):
    _register, _calls = machine
    monkeypatch.setenv("HERDR_EXIT", "7")
    assert run(monkeypatch, "--install") == 7


def test_without_herdr_dt_skips_and_install_says_so_without_failing(machine, monkeypatch, capsys):
    _register, calls = machine
    assert run(monkeypatch, "--installed") == 0
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    assert run(monkeypatch, "--installed") == 1
    assert run(monkeypatch, "--install") == 0
    assert capsys.readouterr().out.startswith("SKIP     herdr not found")
    assert calls() == []
