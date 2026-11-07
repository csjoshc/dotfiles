"""The reviewr pin, the config link attach.py makes and the drift lines dt prints, without Herdr."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.pure
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "wezterm/herdr"))
import reviewr_plugin as pin  # noqa: E402

GITHUB = {"kind": "github", "owner": "persiyanov", "repo": "herdr-reviewr", "resolved_commit": pin.COMMIT}


@pytest.fixture
def home(tmp_path):
    env = {"HOME": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path / "xdg")}
    target = tmp_path / "state/reviewr.toml"
    target.parent.mkdir()
    target.write_text('theme = "catppuccin"\n')
    return env, target, Path(env["XDG_CONFIG_HOME"]) / "herdr/plugins/config/persiyanov.reviewr/config.toml"


def install(env, source=GITHUB):
    registry = Path(env["XDG_CONFIG_HOME"]) / "herdr/plugins.json"
    registry.parent.mkdir(parents=True, exist_ok=True)
    registry.write_text(json.dumps([{"plugin_id": pin.PLUGIN, "source": source}]))


def listed(*plugins):
    return json.dumps({"id": "cli:plugin", "result": {"plugins": list(plugins), "type": "plugin_list"}})


def test_config_dir_follows_xdg_config_home_like_herdr(home, tmp_path):
    env, _target, link = home
    assert pin.config_link(env) == link
    assert pin.config_link({"HOME": str(tmp_path)}) == tmp_path / ".config/herdr/plugins/config/persiyanov.reviewr/config.toml"


def test_links_an_absent_config_once_the_plugin_is_installed(home):
    env, target, link = home
    pin.link_config(env, target)
    assert not link.parent.exists()
    install(env)
    pin.link_config(env, target)
    assert link.is_symlink() and link.resolve() == target.resolve()
    pin.link_config(env, target)
    assert pin.problems(env, target, listed({"plugin_id": pin.PLUGIN, "source": GITHUB})) == []


@pytest.mark.parametrize("existing", ["file", "dangling", "elsewhere"])
def test_never_replaces_what_is_there_and_dt_reports_it(home, tmp_path, existing):
    env, target, link = home
    install(env)
    link.parent.mkdir(parents=True)
    if existing == "file":
        link.write_text('theme = "mine"\n')
    else:
        other = tmp_path / "other.toml"
        if existing == "elsewhere":
            other.write_text("")
        link.symlink_to(other)
    before = link.read_text() if existing == "file" else str(link.readlink())
    pin.link_config(env, target)
    assert (link.read_text() if existing == "file" else str(link.readlink())) == before
    [line] = pin.problems(env, target, listed({"plugin_id": pin.PLUGIN, "source": GITHUB}))
    assert line.startswith(f"WRONG {link} ")


def test_a_dangling_link_to_the_target_is_correct(home):
    env, target, link = home
    target.unlink()
    install(env)
    pin.link_config(env, target)
    assert pin.problems(env, target, listed({"plugin_id": pin.PLUGIN, "source": GITHUB})) == []


def test_missing_plugin_prints_the_pinned_install_command_and_no_link_line(home):
    env, target, _link = home
    assert pin.problems(env, target, listed()) == [
        "MISSING reviewr plugin; install it yourself, it runs a networked third-party build: "
        f"herdr plugin install persiyanov/herdr-reviewr --ref {pin.COMMIT}"]


@pytest.mark.parametrize(("source", "said"), [
    ({**GITHUB, "resolved_commit": "0" * 40}, "at " + "0" * 40),
    ({"kind": "local"}, "not a GitHub install"),
])
def test_another_commit_is_drift_with_the_reinstall_command(home, source, said):
    env, target, _link = home
    install(env, source)
    pin.link_config(env, target)
    assert pin.problems(env, target, listed({"plugin_id": pin.PLUGIN, "source": source})) == [
        f"DRIFT reviewr plugin is {said}, pinned {pin.COMMIT}; reinstall: {pin.INSTALL}"]


def test_installed_without_a_link_says_to_reload(home):
    env, target, link = home
    [line] = pin.problems(env, target, listed({"plugin_id": pin.PLUGIN, "source": GITHUB}))
    assert line == f"MISSING {link}; reload WezTerm and attach.py links it to {target}"


@pytest.mark.parametrize(("stdout", "code", "first"), [
    (listed(), 1, "MISSING reviewr plugin"),
    ("Error: boom", 1, "ERROR herdr plugin list --json gave no plugin list: Error: boom"),
])
def test_check_entry_point_reads_herdr_plugin_list(home, monkeypatch, capsys, stdout, code, first):
    env, _target, _link = home
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("XDG_STATE_HOME", env["HOME"] + "/state-home")
    calls = []

    def run(argv, **kwargs):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, stdout, "")

    monkeypatch.setattr(pin.subprocess, "run", run)
    assert pin.main() == code
    assert calls == [["herdr", "plugin", "list", "--json"]]
    assert capsys.readouterr().out.startswith(first)
