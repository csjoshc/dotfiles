"""bootstrap.sh vault actions against a throwaway home and the sandbox's repo copy.

--capture-vault writes into that copy, so this checkout's obsidian/ is never touched.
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
        return sandbox.result(home, *args, env=env)

    def vault_drift(status: str) -> list[str]:
        # --status also reports the sandbox's own harness drift, which is not this test's business.
        return [line for line in status.splitlines() if line.startswith("DRIFT") and str(vault) in line]

    added = run("--add-vault", str(vault))
    assert added.returncode == 0, added.stdout
    link = vaults / "notes"
    assert link.is_symlink()
    assert os.readlink(link) == str(vault)
    assert (vault / ".obsidian/appearance.json").read_text() == '{"theme":"local"}\n'
    assert (vault / ".obsidian/community-plugins.json").is_file()
    assert not (vault / ".obsidian/vault.gitignore").exists()
    ignore = (vault / ".gitignore").read_text().splitlines()
    assert ".obsidian/workspace.json" in ignore
    assert "Companies/*" in ignore

    status = run("--status")
    assert any("appearance.json" in line for line in vault_drift(status.stdout)), status.stdout
    assert any(line.startswith("vault  notes ") and line.endswith("missing=0") for line in status.stdout.splitlines()), status.stdout

    updated = run("--add-vault", str(vault), "--update")
    assert updated.returncode == 0, updated.stdout
    assert (vault / ".obsidian/appearance.json").read_text() != '{"theme":"local"}\n'
    assert "obsidian-excalidraw-plugin" in (vault / ".obsidian/community-plugins.json").read_text()
    css = vault / ".obsidian/snippets/style.css"
    css.write_bytes(css.read_bytes().replace(b"\n", b"\r\n"))
    quiet = run("--status").stdout
    # The shell's `! grep ^DRIFT` never gated under set -e; it would have failed on the harness line.
    assert vault_drift(quiet) == [], quiet
    assert any(line.startswith("vault  notes ") and line.endswith("drift=0 missing=0")
               for line in quiet.splitlines()), quiet

    (vault / ".obsidian/appearance.json").write_text('{"theme":"captured"}\n')
    captured = run("--capture-vault", str(vault))
    assert captured.returncode == 0, captured.stdout
    assert (base / "appearance.json").read_text() == '{"theme":"captured"}\n'
    assert base.is_relative_to(sandbox.root)

    removed = run("--remove-vault", str(vault))
    assert removed.returncode == 0, removed.stdout
    assert not link.is_symlink() and not link.exists()
    assert vault.is_dir()
    assert "registered" in added.stdout
