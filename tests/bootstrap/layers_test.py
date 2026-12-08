"""The layering in bootstrap.sh: base, then the skills repo, then registered packs, then the agent-sync call-out.

Covers utils/lib/packs.sh and work_template/. The --wezterm dry run, the fresh-home add, the skills dry run and one refusal
run bootstrap.sh; the rest call what its phase 3 calls, in a clone of conftest.py's sandbox. All use a
throwaway HOME with its stubs; nothing real is touched.
"""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
# bootstrap.sh's shell options and the libraries it sources before phase 3, so a pack fails as it would there.
PACKS = 'set -euo pipefail; STAMP=none INCOMPLETE=0; . "$REPO/lib/shell/common.sh"; . "$REPO/utils/lib/packs.sh"; '  # link-ok: base package owns the shared shell library


class Phase3:
    """utils/lib/packs.sh in a sandbox clone, run as the user of one HOME there."""

    def __init__(self, box) -> None:
        self.box, self.home = box, box.home("h")

    def run(self, script: str, *args: str, dry: bool = False) -> subprocess.CompletedProcess[str]:
        """Runs `script` after PACKS; stdout holds stderr too, where pack_add refuses."""
        env = {**os.environ, "HOME": str(self.home), "REPO": str(self.box.repo), "DRY": str(int(dry)),
               "PATH": f"{self.box.bin}{os.pathsep}{os.environ['PATH']}"}
        # conftest.py's bound for a full run: python3 starts per link, and two packs took over 60 s at load 17.
        return subprocess.run(["bash", "-c", PACKS + script, "packs", *args], env=env, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=300)

    def add(self, pack: Path, order: str = "50") -> subprocess.CompletedProcess[str]:
        """What `dt pack add <pack> --order <order>` runs before its setup."""
        return self.run('pack_add "$1" "$2" && packs_install_all', str(pack), order)


def add_with_dt(lib: Phase3, pack: Path, order: str) -> subprocess.CompletedProcess[str]:
    return lib.box.dt(lib.home, "pack", "add", str(pack), "--order", order)


def new_pack(root: Path, name: str) -> Path:
    """A copy of work_template/ at <root>/packs/<name>; the folder name is the pack name."""
    pack = root / "packs" / name
    shutil.copytree(REPO / "work_template", pack, symlinks=True)
    return pack


def entries(d: Path) -> dict[str, bool]:
    """Each name in `d`, mapped to whether it is a symlink."""
    return {p.name: p.is_symlink() for p in d.iterdir()}


def has_line(pattern: str, out: str) -> bool:
    return re.search(pattern, out, re.MULTILINE) is not None


@pytest.fixture
def lib(sandbox_base, tmp_path) -> Phase3:
    # Not sandbox, which marks a test e2e. tmp_path is the root of both, so new_pack takes either.
    return Phase3(sandbox_base.clone(tmp_path))


@pytest.fixture
def acme(tmp_path) -> Path:
    pack = new_pack(tmp_path, "acme-pack")
    # Not in the template: an unchanged copy would make harness/ report a missing example profile.
    (pack / "harness").mkdir()
    (pack / "harness/profiles.json").write_text('{"claude": ["~/.acme-claude"]}\n')
    return pack


def test_a_dry_run_registers_and_links_nothing_but_plans_the_links(lib, acme):
    h = lib.home
    out = lib.run('pack_add "$1" "$2" && packs_install_all', str(acme), "50", dry=True).stdout
    assert not (h / ".config/bootstrap").exists(), "no registry entry"
    assert not (h / ".zshrc.d/50-acme-pack-example.zsh").is_symlink()
    assert has_line(r"^link .*50-acme-pack-example\.zsh", out), out


def test_a_dry_run_through_dt_plans_the_new_packs_links(sandbox, acme):
    h = sandbox.home("p")
    out = sandbox.dt(h, "pack", "add", str(acme), "--dry-run").stdout
    assert not (h / ".config/bootstrap").exists(), "no registry entry"
    assert has_line(r"^link .*50-acme-pack-example\.zsh", out), out
    assert "packs: none registered" not in out, out



def test_the_wezterm_flag_plans_its_install_alongside_a_pack(sandbox, acme):
    out = sandbox.dt(sandbox.home("w"), "pack", "add", str(acme), "--wezterm", "--dry-run").stdout
    assert has_line(r"wezterm@nightly|WezTerm installed", out), out
    # A whole-installer run: only bootstrap.sh decides whether WezTerm is planned.
    out = sandbox.dt(sandbox.home("n"), "pack", "add", str(acme), "--dry-run").stdout
    assert not has_line(r"wezterm@nightly|WezTerm installed", out), out



def test_adding_a_pack_links_each_piece_into_its_drop_in_point(sandbox, acme):
    # Installed, so harness/ creates and gates the pack's Claude profile.
    sandbox.stub("claude", "exit 0")
    h = sandbox.home("h")
    sandbox.dt(h, "pack", "add", str(acme))
    links = {
        ".config/bootstrap/packs.d/50-acme-pack": acme,
        ".zshrc.d/50-acme-pack-example.zsh": acme / "shell/example.zsh",
        ".secrets/mcp.d/50-acme-pack-mcp.example.json": acme / "mcp/mcp.example.json",
        ".config/bootstrap/harness.d/50-acme-pack-profiles.json": acme / "harness/profiles.json",
        ".config/wezterm/local.lua": acme / "wezterm/local.lua",
    }
    assert {target: (h / target).resolve() for target in links} == links
    assert not os.path.lexists(h / ".skills"), "the pack's skill makes no second shared store"
    settings = h / ".acme-claude/settings.json"
    assert settings.is_file() and "merge-gate" in settings.read_text(), "the new profile is gated in the same run"
    local = h / ".gitconfig.local"
    assert local.is_file()
    # boundary reason: git itself is asked what the written .gitconfig.local holds
    email = subprocess.run(["git", "config", "--file", str(local), "--get", "user.email"],
                           capture_output=True, text=True, timeout=30, check=False).stdout
    assert email == "", "the identity example is inert"
    assert not os.path.lexists(h / ".config/secrets/templates.d"), "a pack declares no secret names; bindings do"



@pytest.mark.slow
def test_a_real_file_in_the_way_is_left_alone_and_reported(lib, acme):
    mine = lib.home / ".zshrc.d/50-acme-pack-example.zsh"
    mine.parent.mkdir()
    mine.write_text("mine\n")
    (lib.home / ".gitconfig.local").write_text("me\n")
    out = lib.add(acme).stdout
    assert mine.read_text() == "mine\n" and not mine.is_symlink()
    assert has_line(r"^SKIP .*50-acme-pack-example\.zsh", out), out
    assert (lib.home / ".gitconfig.local").read_text() == "me\n"



@pytest.mark.slow
def test_a_failing_pack_brew_only_warns(lib, acme):
    lib.box.stub("brew", "exit 1")
    result = lib.add(acme)
    assert result.returncode == 0 and (lib.home / ".zshrc.d/50-acme-pack-example.zsh").is_symlink(), result.stdout
    assert has_line(r"^WARN .*brew bundle failed for acme-pack", result.stdout), result.stdout



@pytest.mark.slow
def test_private_skills_stay_in_the_pack(lib, acme):
    out = lib.add(acme).stdout
    assert has_line(r"skills: reconcile .*native", out), out
    lib.run("packs_install_all")
    assert not os.path.lexists(lib.home / ".skills"), "no second shared store"



@pytest.mark.slow
def test_packs_install_in_order_and_a_new_order_replaces_the_entry(lib, tmp_path):
    bravo, alpha = new_pack(tmp_path, "bravo"), new_pack(tmp_path, "alpha")
    lib.add(bravo, "60")
    out = lib.add(alpha, "20").stdout
    assert re.findall(r"^== pack (\S+)", out, re.MULTILINE) == ["alpha", "bravo"]
    assert entries(lib.home / ".zshrc.d") == {"20-alpha-example.zsh": True, "20-alpha-merge-queue.zsh": True,
                                              "60-bravo-example.zsh": True, "60-bravo-merge-queue.zsh": True}
    lib.add(bravo, "10")
    assert entries(lib.home / ".config/bootstrap/packs.d") == {"10-bravo": True, "20-alpha": True}
    assert entries(lib.home / ".zshrc.d") == {"10-bravo-example.zsh": True, "10-bravo-merge-queue.zsh": True,
                                              "20-alpha-example.zsh": True, "20-alpha-merge-queue.zsh": True}



@pytest.mark.parametrize("folder, order, reason, add", [
    # Through dt once, so a refused registration is shown to have stopped before the setup.
    pytest.param("Nope", "50", "is not a directory", add_with_dt, marks=pytest.mark.e2e, id="missing-folder"),
    pytest.param("BadName", "50", "must be lowercase", Phase3.add, id="uppercase-name"),
    pytest.param("alpha", "5", "--order must be two digits", Phase3.add, id="one-digit-order"),
])
def test_a_bad_pack_is_refused(lib, tmp_path, folder, order, reason, add):
    new_pack(tmp_path, "alpha")
    (tmp_path / "packs/BadName").mkdir()
    result = add(lib, tmp_path / "packs" / folder, order)
    assert result.returncode != 0 and reason in result.stdout, result.stdout



@pytest.mark.slow
def test_a_renamed_file_loses_its_old_link_and_foreign_links_survive(lib, tmp_path):
    pack = new_pack(tmp_path, "prune-me")
    lib.add(pack)
    (lib.home / ".zshrc.d/90-foreign.zsh").symlink_to("/usr/bin/true")
    (pack / "shell/example.zsh").rename(pack / "shell/renamed.zsh")
    out = lib.run("packs_install_all").stdout
    assert entries(lib.home / ".zshrc.d") == {"50-prune-me-renamed.zsh": True,
                                              "50-prune-me-merge-queue.zsh": True, "90-foreign.zsh": True}
    assert has_line(r"^prune .*50-prune-me-example\.zsh", out), out
    shutil.rmtree(pack / "skills/example-skill")
    lib.run("packs_install_all")
    assert not (lib.home / ".skills").exists(), "pack cleanup makes no per-user skills store"



def test_removing_a_pack_drops_its_links_and_keeps_the_folder(lib, tmp_path):
    h, pack = lib.home, new_pack(tmp_path, "remove-me")
    lib.add(pack)
    # The remove checks below pass vacuously if the add linked nothing.
    assert entries(h / ".zshrc.d") == {"50-remove-me-example.zsh": True, "50-remove-me-merge-queue.zsh": True}
    (h / ".zshrc.d/90-foreign.zsh").symlink_to("/usr/bin/true")
    lib.run('pack_remove "$1"', "remove-me")
    assert entries(h / ".config/bootstrap/packs.d") == {}
    assert entries(h / ".zshrc.d") == {"90-foreign.zsh": True}
    assert entries(h / ".secrets/mcp.d") == {}
    assert (pack / "README.md").is_file()
    result = lib.run('pack_remove "$1"', "not-there")
    assert result.returncode != 0 and "is not registered" in result.stdout, result.stdout



@pytest.mark.slow
def test_the_packs_check_flags_a_repo_scoped_server_left_in_a_user_scope_config(lib):
    store, cursor = lib.home / ".secrets", lib.home / ".cursor/mcp.json"
    store.mkdir(exist_ok=True)
    cursor.parent.mkdir()
    (store / "mcp.json").write_text(json.dumps({"mcpServers": {"example": {"command": "/bin/sh", "scope": "repo"}}}))
    cursor.write_text(json.dumps({"mcpServers": {"example": {"command": "/bin/sh"}}}))
    status = lib.box.check(lib.home, "packs")
    assert status.returncode == 1, status.stdout
    assert f"DRIFT    repo-mcp: {cursor}: repo-scoped example " in status.stdout, status.stdout
    cursor.write_text(json.dumps({"mcpServers": {}}))
    status = lib.box.check(lib.home, "packs")
    assert status.returncode == 0 and "DRIFT" not in status.stdout, status.stdout



@pytest.mark.slow
def test_the_packs_check_leaves_claude_desktop_and_vs_code_to_their_owner(lib):
    # Neither app gets a rendered project file, so a server kept there is a choice, not a leftover.
    store, support = lib.home / ".secrets", lib.home / "Library/Application Support"
    store.mkdir(exist_ok=True)
    (store / "mcp.json").write_text(json.dumps({"mcpServers": {"example": {"command": "/bin/sh", "scope": "repo"}}}))
    for rel, key in (("Claude/claude_desktop_config.json", "mcpServers"), ("Code/User/mcp.json", "servers")):
        (support / rel).parent.mkdir(parents=True)
        (support / rel).write_text(json.dumps({key: {"example": {"command": "/bin/sh"}}}))
    status = lib.box.check(lib.home, "packs")
    assert status.returncode == 0 and "DRIFT" not in status.stdout, status.stdout



def test_a_folder_that_is_not_a_git_repo_can_be_registered(lib, tmp_path):
    folder = tmp_path / "repos parent"
    folder.mkdir()
    result = lib.run('repo_add "$1"', str(folder))
    assert result.returncode == 0, result.stdout
    link = lib.home / ".config/bootstrap/repos.d/repos parent"
    assert link.is_symlink() and link.samefile(folder)
    result = lib.run('repo_add "$1"', str(tmp_path / "absent"))
    assert result.returncode != 0 and "is not a directory" in result.stdout, result.stdout



@pytest.mark.slow
def test_the_packs_check_shows_the_layers_and_flags_a_missing_pack_folder(lib, tmp_path):
    pack = new_pack(tmp_path, "stat-pack")
    lib.add(pack)
    # The template's repo-scoped http example needs its bridge installed, or the check names it.
    lib.box.stub("mcp-remote", "exit 0")
    status = lib.box.check(lib.home, "packs")
    assert status.returncode == 0 and has_line(r"^base ", status.stdout), status.stdout
    assert has_line(r"^pack 50 +stat-pack .*links ok=[1-9][0-9]* broken=0", status.stdout), status.stdout
    pack.rename(pack.with_name("stat-pack.gone"))
    status = lib.box.check(lib.home, "packs")
    assert status.returncode == 1 and "stat-pack  MISSING" in status.stdout, status.stdout
    # set -e skips the echo unless packs_install_all exits 0; bootstrap.sh prints Done only while INCOMPLETE is 0.
    out = lib.run('packs_install_all; echo "INCOMPLETE=$INCOMPLETE"').stdout
    assert has_line(r"^SKIP .*stat-pack", out) and has_line(r"^INCOMPLETE=0$", out), out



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



@pytest.mark.slow
def test_the_pack_hook_gets_its_context_and_dry_run(lib, tmp_path):
    pack = new_pack(tmp_path, "hook-pack")
    hook = pack / "pack.sh"
    hook.write_text('#!/usr/bin/env bash\n'
                    'echo "ctx $PACK_NAME $PACK_ORDER $PACK_DIR $BOOTSTRAP_DIR args=$*" >> "$HOME/hook.log"\n')
    hook.chmod(0o755)
    log = lib.home / "hook.log"
    context = f"ctx hook-pack 33 {pack.resolve()} {lib.box.repo}"
    lib.add(pack, "33")
    assert log.read_text().splitlines() == [f"{context} args="]
    log.write_text("")
    lib.run("packs_install_all", dry=True)
    assert log.read_text().splitlines() == [f"{context} args=--dry-run"]



def test_rex_is_a_la_carte(sandbox):
    h = sandbox.home("h")
    plain = sandbox.run(h, "--dry-run")
    assert not has_line(r"\.config/rex/", plain), plain
    out = sandbox.run(h, "--rex", "--dry-run")
    assert has_line(r"link .*\.config/rex/init", out), out
    assert not (h / ".config/rex").exists(), "a dry run links nothing"



def test_the_local_model_is_a_la_carte(sandbox):
    h = sandbox.home("h")
    plain = sandbox.run(h, "--dry-run")
    assert has_line(r"link .*qwen-38.*local_llm\.py", plain), plain
    assert not has_line(r"local_llm\.py pull", plain), plain
    out = sandbox.run(h, "--local-llm", "--dry-run")
    assert has_line(r"qwen-38", out) and has_line(r"local_llm\.py pull", out), out
    assert not (h / ".local/bin/qwen-38").is_symlink(), "a dry run links nothing"



def test_dt_pack_remove_runs_the_real_action_and_refuses_a_name_outside_the_registry(lib, tmp_path):
    h, pack = lib.home, new_pack(tmp_path, "remove-me")
    lib.add(pack)
    assert entries(h / ".zshrc.d") == {"50-remove-me-example.zsh": True, "50-remove-me-merge-queue.zsh": True}
    removed = lib.box.dt(h, "pack", "remove", "remove-me")
    assert removed.returncode == 0, removed.stdout
    assert entries(h / ".config/bootstrap/packs.d") == {}
    assert entries(h / ".zshrc.d") == {}
    refused = lib.box.dt(h, "pack", "remove", "../remove-me")
    assert refused.returncode == 2 and "invalid name" in refused.stdout, refused.stdout



def test_dt_repo_add_and_remove_run_the_real_actions(lib, tmp_path):
    folder = tmp_path / "a repo"
    folder.mkdir()
    link = lib.home / ".config/bootstrap/repos.d/a repo"
    added = lib.box.dt(lib.home, "repo", "add", str(folder))
    assert added.returncode == 0, added.stdout
    assert link.is_symlink() and link.samefile(folder)
    removed = lib.box.dt(lib.home, "repo", "remove", str(folder))
    assert removed.returncode == 0, removed.stdout
    assert not link.is_symlink()
    again = lib.box.dt(lib.home, "repo", "remove", str(folder))
    assert again.returncode != 0 and "is not registered" in again.stdout, again.stdout

