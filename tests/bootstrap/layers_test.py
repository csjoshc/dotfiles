"""The layering in bootstrap.sh: base, then the skills repo, then registered packs, then the agent-sync call-out.

Covers lib/packs.sh and work_template/. Every case runs bootstrap.sh against a throwaway HOME with
conftest.py's stubs plus a stub claude; nothing real is touched.
"""

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


def new_pack(sandbox, name: str) -> Path:
    """A copy of work_template/ at <sandbox>/packs/<name>; the folder name is the pack name."""
    pack = sandbox.root / "packs" / name
    shutil.copytree(REPO / "work_template", pack, symlinks=True)
    return pack


def entries(d: Path) -> dict[str, bool]:
    """Each name in `d`, mapped to whether it is a symlink."""
    return {p.name: p.is_symlink() for p in d.iterdir()}


def has_line(pattern: str, out: str) -> bool:
    return re.search(pattern, out, re.MULTILINE) is not None


@pytest.fixture
def sandbox(sandbox):
    # Installed, so harness/ creates and gates the pack's Claude profile.
    sandbox.stub("claude", "exit 0")
    return sandbox


@pytest.fixture
def acme(sandbox) -> Path:
    pack = new_pack(sandbox, "acme-pack")
    # Not in the template: an unchanged copy would make harness/ report a missing example profile.
    (pack / "harness").mkdir()
    (pack / "harness/profiles.json").write_text('{"claude": ["~/.acme-claude"]}\n')
    return pack


def test_a_dry_run_registers_and_links_nothing_but_plans_the_links(sandbox, acme):
    h = sandbox.home("h")
    out = sandbox.run(h, "--add-pack", str(acme), "--dry-run")
    assert not (h / ".config/bootstrap").exists(), "no registry entry"
    assert not (h / ".zshrc.d/50-acme-pack-example.zsh").is_symlink()
    assert has_line(r"^link .*50-acme-pack-example\.zsh", out), out
    assert not has_line(r"wezterm@nightly|WezTerm installed", out), out
    out = sandbox.run(h, "--add-pack", str(acme), "--wezterm", "--dry-run")
    assert has_line(r"wezterm@nightly|WezTerm installed", out), out


def test_adding_a_pack_links_each_piece_into_its_drop_in_point(sandbox, acme):
    h = sandbox.home("h")
    sandbox.run(h, "--add-pack", str(acme))
    links = {
        ".config/bootstrap/packs.d/50-acme-pack": acme,
        ".zshrc.d/50-acme-pack-example.zsh": acme / "shell/example.zsh",
        ".config/secrets/templates.d/50-acme-pack-work.env.example": acme / "secrets/work.env.example",
        ".secrets/mcp.d/50-acme-pack-mcp.example.json": acme / "mcp/mcp.example.json",
        ".config/bootstrap/harness.d/50-acme-pack-profiles.json": acme / "harness/profiles.json",
        ".config/wezterm/local.lua": acme / "wezterm/local.lua",
    }
    assert {target: (h / target).resolve() for target in links} == links
    settings = h / ".acme-claude/settings.json"
    assert settings.is_file() and "merge-gate" in settings.read_text(), "the new profile is gated in the same run"
    local = h / ".gitconfig.local"
    assert local.is_file()
    email = subprocess.run(["git", "config", "--file", str(local), "--get", "user.email"],
                           capture_output=True, text=True, timeout=30, check=False).stdout
    assert email == "", "the identity example is inert"
    out = sandbox.run(h, "--secrets")
    assert "EXAMPLE_TOKEN: empty" in out, out
    assert oct((h / ".config/secrets/work.env").stat().st_mode & 0o777) == "0o600"


def test_a_second_run_changes_nothing(sandbox, acme):
    h = sandbox.home("h")
    sandbox.run(h, "--add-pack", str(acme))
    out = sandbox.run(h)
    assert re.findall(r"^(?:link|prune) .*", out, re.MULTILINE) == []


def test_a_real_file_in_the_way_is_left_alone_and_reported(sandbox, acme):
    h = sandbox.home("h")
    mine = h / ".zshrc.d/50-acme-pack-example.zsh"
    mine.parent.mkdir()
    mine.write_text("mine\n")
    (h / ".gitconfig.local").write_text("me\n")
    out = sandbox.run(h, "--add-pack", str(acme))
    assert mine.read_text() == "mine\n" and not mine.is_symlink()
    assert has_line(r"^SKIP .*50-acme-pack-example\.zsh", out), out
    assert (h / ".gitconfig.local").read_text() == "me\n"


def test_a_failing_pack_brew_only_warns(sandbox, acme):
    # new_pack puts every pack under packs/; a broken base Brewfile is meant to stop the run.
    sandbox.stub("brew", 'case "$*" in */packs/*) exit 1 ;; esac\nexit 0')
    h = sandbox.home("h")
    result = sandbox.result(h, "--add-pack", str(acme))
    assert result.returncode == 0 and (h / ".zshrc.d/50-acme-pack-example.zsh").is_symlink(), result.stdout
    assert has_line(r"^WARN .*brew bundle failed for acme-pack", result.stdout), result.stdout


def test_private_skills_stay_in_the_pack(sandbox, acme):
    h = sandbox.home("h")
    out = sandbox.run(h, "--add-pack", str(acme))
    assert has_line(r"skills: reconcile .*native", out), out
    sandbox.run(h)
    assert not os.path.lexists(h / ".skills"), "no second shared store"


def test_packs_install_in_order_and_a_new_order_replaces_the_entry(sandbox):
    h = sandbox.home("h")
    bravo, alpha = new_pack(sandbox, "bravo"), new_pack(sandbox, "alpha")
    sandbox.run(h, "--add-pack", str(bravo), "--order", "60")
    out = sandbox.run(h, "--add-pack", str(alpha), "--order", "20")
    assert re.findall(r"^== pack (\S+)", out, re.MULTILINE) == ["alpha", "bravo"]
    assert entries(h / ".zshrc.d") == {"20-alpha-example.zsh": True, "60-bravo-example.zsh": True}
    sandbox.run(h, "--add-pack", str(bravo), "--order", "10")
    assert entries(h / ".config/bootstrap/packs.d") == {"10-bravo": True, "20-alpha": True}
    assert entries(h / ".zshrc.d") == {"10-bravo-example.zsh": True, "20-alpha-example.zsh": True}


@pytest.mark.parametrize("folder, args, reason", [
    ("Nope", [], "is not a directory"),
    ("BadName", [], "must be lowercase"),
    ("alpha", ["--order", "5"], "--order must be two digits"),
], ids=["missing-folder", "uppercase-name", "one-digit-order"])
def test_a_bad_pack_is_refused(sandbox, folder, args, reason):
    new_pack(sandbox, "alpha")
    (sandbox.root / "packs/BadName").mkdir()
    result = sandbox.result(sandbox.home("h"), "--add-pack", str(sandbox.root / "packs" / folder), *args)
    assert result.returncode != 0 and reason in result.stdout, result.stdout


def test_a_renamed_file_loses_its_old_link_and_foreign_links_survive(sandbox):
    h = sandbox.home("h")
    pack = new_pack(sandbox, "prune-me")
    sandbox.run(h, "--add-pack", str(pack))
    (h / ".zshrc.d/90-foreign.zsh").symlink_to("/usr/bin/true")
    (pack / "shell/example.zsh").rename(pack / "shell/renamed.zsh")
    out = sandbox.run(h)
    assert entries(h / ".zshrc.d") == {"50-prune-me-renamed.zsh": True, "90-foreign.zsh": True}
    assert has_line(r"^prune .*50-prune-me-example\.zsh", out), out
    shutil.rmtree(pack / "skills/example-skill")
    sandbox.run(h)
    assert not (h / ".skills").exists(), "pack cleanup makes no per-user skills store"


def test_removing_a_pack_drops_its_links_and_keeps_the_folder(sandbox):
    h = sandbox.home("h")
    pack = new_pack(sandbox, "remove-me")
    sandbox.run(h, "--add-pack", str(pack))
    # The remove checks below pass vacuously if the add linked nothing.
    assert entries(h / ".zshrc.d") == {"50-remove-me-example.zsh": True}
    (h / ".zshrc.d/90-foreign.zsh").symlink_to("/usr/bin/true")
    sandbox.run(h, "--remove-pack", "remove-me")
    assert entries(h / ".config/bootstrap/packs.d") == {}
    assert entries(h / ".zshrc.d") == {"90-foreign.zsh": True}
    assert entries(h / ".secrets/mcp.d") == {}
    assert (pack / "README.md").is_file()
    result = sandbox.result(h, "--remove-pack", "not-there")
    assert result.returncode != 0 and "is not registered" in result.stdout, result.stdout


def test_status_shows_the_layers_and_flags_a_missing_pack_folder(sandbox):
    h = sandbox.home("h")
    pack = new_pack(sandbox, "stat-pack")
    sandbox.run(h, "--add-pack", str(pack))
    out = sandbox.run(h, "--status")
    assert has_line(r"^base ", out), out
    assert has_line(r"^pack 50 +stat-pack .*links ok=[1-9][0-9]* broken=0", out), out
    pack.rename(pack.with_name("stat-pack.gone"))
    out = sandbox.run(h, "--status")
    assert "stat-pack  MISSING" in out, out
    out = sandbox.run(h)
    assert has_line(r"^SKIP .*stat-pack", out) and has_line(r"^Done", out), out


def test_skills_come_from_this_repository_and_legacy_data_is_left_alone(sandbox):
    h = sandbox.home("h")
    (h / ".skills").mkdir()
    (h / ".skills/marker").write_text("legacy\n")
    result = sandbox.result(h, "--dry-run")
    out = result.stdout
    assert result.returncode == 0, out
    assert f"Skills: {sandbox.repo}/skills" in out, out
    assert (h / ".skills/marker").read_text() == "legacy\n" and not (h / ".skills/.git").exists()
    assert "git clone" not in out and "SKILLS_REPO" not in out, out


def test_the_pack_hook_gets_its_context_and_dry_run(sandbox):
    h = sandbox.home("h")
    pack = new_pack(sandbox, "hook-pack")
    hook = pack / "pack.sh"
    hook.write_text('#!/usr/bin/env bash\n'
                    'echo "ctx $PACK_NAME $PACK_ORDER $PACK_DIR $BOOTSTRAP_DIR args=$*" >> "$HOME/hook.log"\n')
    hook.chmod(0o755)
    log = h / "hook.log"
    context = f"ctx hook-pack 33 {pack.resolve()} {sandbox.repo}"
    sandbox.run(h, "--add-pack", str(pack), "--order", "33")
    assert log.read_text().splitlines() == [f"{context} args="]
    log.write_text("")
    sandbox.run(h, "--dry-run")
    assert log.read_text().splitlines() == [f"{context} args=--dry-run"]
