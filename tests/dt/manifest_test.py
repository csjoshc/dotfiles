"""The checkout's components.json: it validates, owns what it runs and ships, and runs every utils/lib/check.sh name."""
import json
import os
import re
import sys

import pytest
from dtcase import ROOT

sys.path.insert(0, str(ROOT / "utils" / "tools"))
import dt_core  # noqa: E402

pytestmark = pytest.mark.pure


def manifest() -> dict:
    return json.loads((ROOT / "components.json").read_text())


def test_real_manifest_validates():
    assert len(dt_core.validate_manifest(manifest())) >= 20


def test_real_manifest_argv_scripts_inside_owns():
    checked = 0
    for entry in manifest()["components"]:
        if not entry["owns"]:
            continue
        for key in ("check", "apply"):
            for arg in entry.get(key) or []:
                rel = os.path.normpath(arg)
                # utils/lib/check.sh is the shared dispatcher, owned by no single component (dt lint exempts it).
                if (ROOT / rel).is_file() and rel != "utils/lib/check.sh":
                    checked += 1
                    assert dt_core.owned_files([rel], entry["owns"]), f"{entry['id']} {key} runs {rel} outside owns"
    assert checked >= 8


def test_runtime_files_a_component_ships_or_runs_are_owned_by_it():
    """A file outside owns never marks its component changed: the gap lint cannot see."""
    by_id = {e["id"]: e for e in manifest()["components"]}

    def assert_owned(cid, rel):
        assert (ROOT / rel).exists(), rel
        assert dt_core.owned_files([rel], by_id[cid]["owns"]), f"{cid} does not own {rel}"

    conf = (ROOT / "wezterm/tmux/tmux.conf").read_text()
    wsl_run = set(re.findall(r'BOOTSTRAP_WSL/([\w.-]+)', conf))
    assert len(wsl_run) >= 5
    for name in wsl_run | {"project_label.py", "tmux.conf"}:  # bar.py imports project_label
        assert_owned("wezterm-tmux", f"wsl/{name}")
    for name in re.findall(r'wsl/([\w.-]+\.py)', (ROOT / "wezterm/lib/panes.lua").read_text()):
        assert_owned("wezterm-lib", f"wsl/{name}")
    shipped = re.findall(r'\$HERE/\.\./wsl/|lib/([\w]+\.py)', (ROOT / "iterm2/install.sh").read_text())
    for name in {n for n in shipped if n and (ROOT / "wsl" / n).exists()}:
        assert_owned("iterm2", f"wsl/{name}")
    for cid in ("wezterm-herdr", "windows-wezterm", "wsl-base"):
        for name in ("attach.py", "config.py", "bindings.json", "macros.py", "launch.py", "herdr-plugin.toml",
                     "reviewr_plugin.py", "agentglass_plugin.py"):
            assert_owned(cid, f"wezterm/herdr/{name}")
    assert_owned("wezterm-herdr", "wsl/herdr_backend.py")
    assert_owned("wezterm-herdr", "wsl/herdr_commands.py")


def test_reviewr_install_stays_a_reported_manual_step():
    """The install runs a networked third-party build, so dt up must never run it."""
    entry = next(e for e in manifest()["components"] if e["id"] == "herdr-reviewr")
    assert (entry["owns"], entry["apply"], entry["platforms"]) == ([], None, ["mac", "linux"])
    assert entry["check"] == ["python3", "-B", "wezterm/herdr/reviewr_plugin.py"]


def test_agentglass_plugin_is_reported_and_only_bootstrap_installs_it():
    """dt is advisory for it: the check prints the pinned command, and dt up has nothing to run."""
    entry = next(e for e in manifest()["components"] if e["id"] == "herdr-agentglass")
    assert (entry["owns"], entry["apply"], entry["platforms"]) == ([], None, ["mac", "linux"])
    assert entry["check"] == ["python3", "-B", "wezterm/herdr/agentglass_plugin.py"]
    assert entry["installed"] == [*entry["check"], "--installed"]


def test_wsl_harness_parts_match_wsl_config():
    """The 18 parts dt checks on WSL are the 18 linux/lib/config.sh applies, or run-down hides one."""
    part = re.compile(r"\b[a-z]+\.[a-z_]+\b")
    entry = next(e for e in manifest()["components"] if e["id"] == "wsl-harness")
    listed = []
    for cmd in (entry["check"], entry["apply"]):
        found = part.findall(" ".join(cmd))
        found.remove("apply.py")
        listed.append(found)
    apply_inv = ((ROOT / "linux/lib/config.sh").read_text()
                 .split("harness/apply.py", 1)[1].split("|| return", 1)[0])
    applied = part.findall(apply_inv)
    assert len(set(applied)) == 18
    # Order already differs between check and apply inside components.json, so compare sorted.
    assert [sorted(l) for l in listed] == [sorted(applied)] * 2


def test_every_check_sh_name_is_run_by_a_component():
    usage = re.search(r'^names="([^"]*)"', (ROOT / "utils/lib/check.sh").read_text(), re.M)
    assert usage
    run = set()
    for entry in manifest()["components"]:
        for key in ("check", "installed"):
            argv = entry.get(key) or []
            argv = argv[1:] if argv[:1] == ["bash"] else argv
            if argv[:1] == ["utils/lib/check.sh"]:
                run.add(argv[1])
    assert run == set(usage[1].split()) - {"<bundle>"}
