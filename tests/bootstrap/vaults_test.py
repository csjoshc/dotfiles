"""dt vault against a throwaway home and the sandbox's repo copy.

dt vault capture writes into that copy, so this checkout's obsidian/ is never touched.
"""

import os


def test_a_vault_can_be_registered_updated_captured_and_removed(sandbox):
    # red-first: exempt characterization of the shell suite this file replaced
    home = sandbox.root / "home"
    home.mkdir()
    vault = sandbox.root / "notes"
    (vault / ".obsidian").mkdir(parents=True)
    (vault / ".obsidian/appearance.json").write_text('{"theme":"local"}\n')
    (vault / ".obsidian/community-plugins.json").write_text('["obsidian-excalidraw-plugin"]\n')
    (vault / ".gitignore").write_text(".DS_Store\nCompanies/*\n")
    vaults = home / ".config/bootstrap/vaults.d"
    base = sandbox.repo / "obsidian"
    env = {"BOOTSTRAP_VAULTS_DIR": str(vaults), "BOOTSTRAP_OBSIDIAN_BASE": str(base)}

    def run(*args: str):
        return sandbox.dt(home, "vault", *args, env=env)

    def vault_drift(status: str) -> list[str]:
        return [line for line in status.splitlines() if line.startswith("DRIFT")]

    added = run("add", str(vault))
    assert added.returncode == 0, added.stdout
    link = vaults / "notes"
    assert link.is_symlink()
    assert os.readlink(link) == str(vault)
    assert (vault / ".obsidian/appearance.json").read_text() == '{"theme":"local"}\n'
    assert (vault / ".obsidian/community-plugins.json").is_file()
    assert not (vault / ".obsidian/vault.gitignore").exists()
    # The layer's component.json is dt's manifest, not an Obsidian file.
    assert not (vault / ".obsidian/component.json").exists()
    ignore = (vault / ".gitignore").read_text().splitlines()
    assert ".obsidian/workspace.json" in ignore
    assert "Companies/*" in ignore

    status = sandbox.check(home, "vaults", env=env)
    assert status.returncode == 1 and any("appearance.json" in line for line in vault_drift(status.stdout)), status.stdout
    assert any(line.startswith("vault  notes ") and line.endswith("missing=0") for line in status.stdout.splitlines()), status.stdout

    updated = run("add", str(vault), "--update")
    assert updated.returncode == 0, updated.stdout
    assert (vault / ".obsidian/appearance.json").read_text() != '{"theme":"local"}\n'
    assert "obsidian-excalidraw-plugin" in (vault / ".obsidian/community-plugins.json").read_text()
    css = vault / ".obsidian/snippets/style.css"
    css.write_bytes(css.read_bytes().replace(b"\n", b"\r\n"))
    quiet = sandbox.check(home, "vaults", env=env)
    assert quiet.returncode == 0 and vault_drift(quiet.stdout) == [], quiet.stdout
    assert any(line.startswith("vault  notes ") and line.endswith("drift=0 missing=0")
               for line in quiet.stdout.splitlines()), quiet.stdout

    (vault / ".obsidian/appearance.json").write_text('{"theme":"captured"}\n')
    captured = run("capture", str(vault))
    assert captured.returncode == 0, captured.stdout
    assert (base / "appearance.json").read_text() == '{"theme":"captured"}\n'
    assert base.is_relative_to(sandbox.root)

    removed = run("remove", str(vault))
    assert removed.returncode == 0, removed.stdout
    assert not link.is_symlink() and not link.exists()
    assert vault.is_dir()
    assert "registered" in added.stdout


# def test_vault_remove_needs_neither_git_nor_jq(sandbox_base, tmp_path):
#     # Not the sandbox fixture, which marks a test e2e; the remove only unlinks the registration.
#     box = sandbox_base.clone(tmp_path)
#     home, vault = box.home("h"), tmp_path / "notes"
#     vault.mkdir()
#     vaults = home / ".config/bootstrap/vaults.d"
#     vaults.mkdir(parents=True)
#     (vaults / "notes").symlink_to(vault)
#     tools = tmp_path / "tools"  # a PATH with no git and no jq
#     tools.mkdir()
#     for name in ("bash", "basename", "date", "dirname", "readlink", "rm", "uname"):
#         (tools / name).symlink_to(shutil.which(name))
#     removed = box.admin(home, "vault-remove", str(vault), env={"PATH": str(tools), "BOOTSTRAP_VAULTS_DIR": str(vaults)})
#     assert removed.returncode == 0, removed.stdout
#     assert not (vaults / "notes").is_symlink()
#     assert vault.is_dir()
