"""The checkout's manifest (every */component.json fragment merged with components.json): it
validates, owns what it runs and ships, and runs every utils/lib/check.sh name."""
import os
import re
import sys
from functools import cache

import pytest
from dtcase import ROOT, load_dt, real_manifest

sys.path.insert(0, str(ROOT / "utils" / "tools"))
import dt_core  # noqa: E402

pytestmark = pytest.mark.pure


@cache
def manifest() -> dict:
    return real_manifest()


@cache
def entries() -> list[dict]:
    """Validated entries: a string check or installed is expanded to its check.sh argv."""
    return dt_core.validate_manifest(manifest(), shared_scripts=load_dt().SHARED_SCRIPTS)


def test_real_manifest_validates():
    assert len(entries()) >= 20


def _entry(**extra):
    return {"id": "x", "owns": ["x/**"], "check": ["true"], **extra}


def test_emit_absent_validates_as_none():
    [entry] = dt_core.validate_manifest({"components": [_entry()]}, shared_scripts=("utils/lib/check.sh",))
    assert entry["emit"] is None
    assert entry["apply"] is None


@pytest.mark.parametrize("emit", ["x/emit.py", [123], [], 42])
def test_malformed_emit_is_rejected(emit):
    with pytest.raises(dt_core.ManifestError, match=r"component 'x': emit must be an argv list, not a string"):
        dt_core.validate_manifest({"components": [_entry(emit=emit)]}, shared_scripts=("utils/lib/check.sh",))


def test_valid_emit_is_preserved_without_string_dispatch():
    [entry] = dt_core.validate_manifest({"components": [_entry(emit=["python3", "-B", "x/emit.py"])]},
                                        shared_scripts=("utils/lib/check.sh",))
    assert entry["emit"] == ["python3", "-B", "x/emit.py"]


@pytest.mark.parametrize("timeout", [float("inf"), float("nan"), 601, 10**9])
def test_unbounded_timeouts_are_rejected(timeout):
    with pytest.raises(dt_core.ManifestError, match="apply_timeout"):
        dt_core.validate_manifest({"components": [_entry(apply_timeout=timeout)]},
                                  shared_scripts=("utils/lib/check.sh",))


def test_the_largest_declared_timeout_still_validates():
    [entry] = dt_core.validate_manifest({"components": [_entry(apply_timeout=600)]},
                                        shared_scripts=("utils/lib/check.sh",))
    assert entry["apply_timeout"] == 600


def test_generator_discovery_matches_validated_emit_entries():
    """The generator discovers producers with its own minimal glob; pin it to the validated manifest."""
    import terminal_bindings

    discovered = terminal_bindings.discover_producers(ROOT)
    validated = sorted((e["id"], e["emit"]) for e in entries() if e["emit"] is not None)
    assert [(p["id"], p["emit"]) for p in discovered] == validated
    assert discovered, "the real repo declares producers"


def test_root_index_is_ids_only():
    """components.json carries no component of its own: the ids index the fragments define."""
    import json as _json
    root = _json.loads((ROOT / "components.json").read_text())
    assert root["components"] == []
    assert root["ids"] == sorted(e["id"] for e in manifest()["components"])


@pytest.mark.parametrize("platform,supported", [("mac", True), ("linux", True), ("wsl", True), ("windows", False)])
def test_av_runtime_can_be_checked_and_repaired_on_its_supported_hosts(monkeypatch, platform, supported):
    dt = load_dt()
    monkeypatch.setattr(dt.host_platform, "current_host", lambda: {"runtime": platform})
    by_id = {entry["id"]: entry for entry in entries()}
    for name in ("av", "av-runtime"):
        result = dt.observe_entry(by_id[name], str(ROOT), True, lambda: [])
        assert ("skip" not in result) == supported
    assert by_id["av-runtime"]["apply"] == ["python3", "-B", "av/runtime.py", "--install"]


def test_wezterm_own_config_rows_wait_for_the_app():
    """WezTerm is opt-in on Mac, so only its entry file skips without the app; the notify plugin also
    flags iTerm2 and Rex panes, and the shared runtime rows stay checked because WSL, Herdr and Rex
    read those files."""
    by_id = {entry["id"]: entry for entry in manifest()["components"]}
    assert by_id["wezterm-entry"]["installed"] == "app WezTerm.app"
    for cid in ("opencode-plugin", "wezterm-herdr", "wezterm-lib", "wezterm-tmux"):
        assert not by_id[cid].get("installed")


def test_real_manifest_argv_scripts_inside_owns():
    checked = 0
    for entry in entries():
        if not entry["owns"]:
            continue
        for key in ("check", "apply", "emit"):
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

    assert_owned("av-runtime", "av/client/capture.js")
    conf = (ROOT / "wezterm/tmux/tmux.conf").read_text()
    # BOOTSTRAP_WSL names the herdr/ folder the overlay's helpers moved to; the shared base
    # config it sources first lives in lib/tmux/.
    helper_run = set(re.findall(r'BOOTSTRAP_WSL/([\w-][\w.-]*)', conf))
    assert len(helper_run) >= 5
    for name in helper_run:
        assert_owned("wezterm-tmux", f"herdr/{name}")
    assert_owned("wezterm-tmux", "lib/tmux/base.conf")
    assert_owned("windows-wezterm", "lib/terminal_target.py")
    for name in re.findall(r'wsl/([\w.-]+\.py)', (ROOT / "wezterm/lib/panes.lua").read_text()):
        assert_owned("wezterm-lib", f"wsl/{name}")
    shipped = re.findall(r'\$HERE/\.\./wsl/|lib/([\w]+\.py)', (ROOT / "iterm2/install.sh").read_text())
    for name in {n for n in shipped if n and (ROOT / "wsl" / n).exists()}:
        assert_owned("iterm2", f"wsl/{name}")
    for cid in ("wezterm-herdr", "windows-wezterm", "wsl-base"):
        for name in ("attach.py", "config.py", "macros.py"):
            assert_owned(cid, f"wezterm/herdr/{name}")
        for name in ("bindings.json", "launch.py", "herdr-plugin.toml"):
            assert_owned(cid, f"herdr/{name}")
    assert_owned("wezterm-herdr", "herdr/herdr_backend.py")
    assert_owned("wezterm-herdr", "herdr/herdr_commands.py")


def bootstrap_parts(profile: str) -> list[str]:
    """The harness parts linux_configure_shared applies for one profile: the base list plus
    the extras each `[[ $profile == <not-this> ]] || parts+=(...)` line keeps out."""
    config = (ROOT / "lib/platform/config.sh").read_text()  # link-ok: base package owns the platform library
    part = re.compile(r"\b[a-z]+\.[a-z_]+\b")
    base = re.search(r"local parts=\(([^)]*)\)", config)
    assert base, "linux_configure_shared part list not found"
    applied = part.findall(base[1])
    for excluded, names in re.findall(r"\[\[ \$profile == (\w+) \]\] \|\| parts\+=\(([^)]*)\)", config):
        if profile != excluded:
            applied += part.findall(names)
    return applied


@pytest.mark.parametrize("profile", ["wsl", "linux"])
def test_harness_parts_match_bootstrap(profile):
    """The parts dt checks for a profile are the ones linux_configure_shared applies there."""
    entry = next(e for e in manifest()["components"] if e["id"] == f"{profile}-harness")
    parts = bootstrap_parts(profile)
    assert parts and len(set(parts)) == len(parts)
    prefixes = {
        "check": ["python3", "-B", "harness/apply.py", "--check", "--profile", profile],
        "apply": ["python3", "harness/apply.py", "--profile", profile],
    }
    for action, prefix in prefixes.items():
        argv = entry[action]
        assert argv[:len(prefix)] == prefix, action
        assert sorted(argv[len(prefix):]) == sorted(parts), action

def test_every_check_sh_name_is_run_by_a_component():
    adapters = ("utils/lib/check.sh", "linux/check.sh")
    declared = {}
    for adapter in adapters:
        usage = re.search(r'^names="([^"]*)"', (ROOT / adapter).read_text(), re.M)
        assert usage, adapter
        declared[adapter] = set(usage[1].split())
    run = set()
    for entry in entries():
        for key in ("check", "installed"):
            argv = entry.get(key) or []
            argv = argv[1:] if argv[:1] == ["bash"] else argv
            if argv and argv[0] in adapters:
                # The dispatcher a component names must accept the subcommand it passes it.
                assert argv[1] in declared[argv[0]], f"{entry['id']} {key} names {argv[1]} not in {argv[0]}"
                run.add(argv[1])
    assert run == set().union(*declared.values()) - {"<bundle>"}


def test_no_hint_or_title_sends_the_user_to_a_bootstrap_script():
    """dt setup is the rerun and dt vault the vault refresh, so no hint names a bootstrap script."""
    named = [e["id"] for e in manifest()["components"]
             for text in (e.get("title", ""), (e.get("activate") or {}).get("hint", ""))
             if re.search(r"bootstrap(-wsl)?\.sh|rerun bootstrap", text)]
    assert named == []


def test_linux_host_rows_are_read_only():
    ids = {"linux-deadman", "linux-host", "linux-paseo", "linux-rex", "linux-tailscale", "linux-watchdog"}
    rows = {row["id"]: row for row in manifest()["components"] if row["id"] in ids}
    assert rows.keys() == ids
    for row in rows.values():
        assert row["platforms"] == ["linux"]
        assert row["owns"] == []
        assert row["apply"] is None
