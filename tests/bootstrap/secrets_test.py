"""bootstrap.sh --secrets: templates, overlays, modes, and hints. Values are never printed.

Every bootstrap.sh run uses conftest.py's committed repo copy against a throwaway HOME with its
stubs. The tracked templates declare no names; overlays supply them.
"""

import hashlib
import os
import re
import stat
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
FAKE = "FAKEVALUE_not_a_real_secret_123"
WORK_OVERLAY = (
    "# Atlassian API token for Jira.\nJIRA_API_TOKEN=\n"
    "# Atlassian API token for Confluence.\nCONFLUENCE_API_TOKEN=\n"
    "# Confluence site base URL, not a secret.\nCONFLUENCE_URL=\n"
    "# Atlassian account email, not a secret.\nCONFLUENCE_USERNAME=\n"
)
PERSONAL_OVERLAY = "# Test personal token.\nPERSONAL_ONE=\n"
pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="secrets.sh uses BSD stat")


def mode(path: Path) -> str:
    return format(stat.S_IMODE(path.stat().st_mode), "o")


def sec(home: Path) -> Path:
    return home / ".config/secrets"


def work_overlay(home: Path) -> None:
    dest = sec(home) / "templates.d"
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "10-work-core.env.example").write_text(WORK_OVERLAY)


def personal_overlay(home: Path) -> None:
    dest = sec(home) / "templates.d"
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "20-test-personal.env.example").write_text(PERSONAL_OVERLAY)


def secrets_setup(box, home: Path) -> None:
    """What --secrets runs, under bootstrap.sh's shell options."""
    script = 'set -euo pipefail; DRY=0; . "$REPO/utils/lib/common.sh"; . "$REPO/utils/lib/secrets.sh"; secrets_setup'
    subprocess.run(["bash", "-c", script], env={**os.environ, "HOME": str(home), "REPO": str(box.repo)},
                   capture_output=True, timeout=60, check=True)


def test_a_dry_run_creates_nothing_while_no_name_is_declared(sandbox):
    # red-first: exempt characterization of the shell suite this file replaced
    home = sandbox.home("home")
    before = sorted(home.rglob("*"))
    result = sandbox.result(home, "--secrets", "--dry-run")
    out = result.stdout
    assert result.returncode == 0, out
    assert sorted(home.rglob("*")) == before
    assert re.search(r"^skip .*work\.env: no work names", out, re.M), out
    assert re.search(r"^create .*work\.env", out, re.M) is None, out
    assert re.search(r"^skip .*personal\.env: no personal names", out, re.M), out
    assert re.search(r"^create .*personal\.env", out, re.M) is None, out


def test_overlays_create_private_files_that_do_not_cross(sandbox):
    # red-first: exempt characterization of the shell suite this file replaced
    home = sandbox.home("home")
    first = sandbox.run(home, "--secrets")
    assert mode(sec(home)) == "700", first
    assert not (sec(home) / "work.env").exists()
    assert not (sec(home) / "personal.env").exists()
    work_overlay(home)
    personal_overlay(home)
    out = sandbox.run(home, "--secrets")
    assert re.search(r"^create .*work\.env", out, re.M), out
    assert mode(sec(home) / "work.env") == "600"
    assert "JIRA_API_TOKEN=" in (sec(home) / "work.env").read_text().splitlines()
    assert re.search(r"^create .*personal\.env", out, re.M), out
    assert mode(sec(home) / "personal.env") == "600"
    assert "PERSONAL_ONE=" in (sec(home) / "personal.env").read_text().splitlines()
    assert not any(line.startswith("PERSONAL_ONE=") for line in (sec(home) / "work.env").read_text().splitlines())
    assert not any(line.startswith("JIRA_API_TOKEN=") for line in (sec(home) / "personal.env").read_text().splitlines())
    assert str(sandbox.repo / "skills/shared/credential_exec.py") in out
    assert "source ~/.config/secrets/work.env" not in out
    assert re.search(r"Do not source.*global shell", out), out
    assert "GUI apps" in out
    assert re.search(r"JIRA_API_TOKEN: empty$", out, re.M), out


def test_existing_values_are_kept_and_a_second_run_changes_nothing(sandbox):
    # red-first: exempt characterization of the shell suite this file replaced
    home = sandbox.home("home")
    work_overlay(home)
    personal_overlay(home)
    sandbox.run(home, "--secrets")
    work = sec(home) / "work.env"
    personal = sec(home) / "personal.env"
    work.write_text(f"JIRA_API_TOKEN={FAKE}\nEXTRA_ONE={FAKE}\nPERSONAL_ONE={FAKE}\n")
    personal.write_text(f"JIRA_API_TOKEN={FAKE}\n")
    work.chmod(0o644)
    personal.chmod(0o644)
    sec(home).chmod(0o755)
    out = sandbox.run(home, "--secrets")
    assert sum(line.endswith(f"={FAKE}") for line in work.read_text().splitlines()) == 3
    assert "PERSONAL_ONE=" in personal.read_text().splitlines()
    assert any(line.startswith("# Test personal token") for line in personal.read_text().splitlines())
    assert re.search(r"^append .*PERSONAL_ONE", out, re.M), out
    before = hashlib.sha256(work.read_bytes()).hexdigest()
    personal_before = hashlib.sha256(personal.read_bytes()).hexdigest()
    assert mode(work) == "600"
    assert mode(personal) == "600"
    assert f"JIRA_API_TOKEN={FAKE}" in personal.read_text().splitlines()
    assert "owner-only migration: PERSONAL_ONE from work.env to personal.env" in out
    assert "owner-only migration: JIRA_API_TOKEN from personal.env to work.env" in out
    assert mode(sec(home)) == "700"
    assert re.search(r"JIRA_API_TOKEN: set$", out, re.M), out
    assert "CONFLUENCE_USERNAME: empty" in out
    leaky = sandbox.run(home, "--secrets", env={"CONFLUENCE_USERNAME": FAKE})
    assert "CONFLUENCE_USERNAME: empty" in leaky
    assert "EXTRA_ONE: not in the template" in out
    assert FAKE not in out
    again_out = sandbox.run(home, "--secrets")
    assert hashlib.sha256(work.read_bytes()).hexdigest() == before
    assert hashlib.sha256(personal.read_bytes()).hexdigest() == personal_before
    assert re.search(r"^append ", again_out, re.M) is None, again_out
    assert re.search(r"^ok .*work\.env", again_out, re.M), again_out
    work.chmod(0o644)
    sandbox.run(home, "--secrets", "--dry-run")
    assert mode(work) == "644"


@pytest.mark.slow
def test_the_secrets_hint_follows_what_is_declared_and_never_prints_a_value(sandbox_base, tmp_path):
    # red-first: exempt characterization of the shell suite this file replaced
    clone = sandbox_base.clone(tmp_path)  # not sandbox, which marks a test e2e: this runs no bootstrap.sh
    home = clone.home("home")
    work_overlay(home)
    out = clone.check(home, "secrets").stdout
    assert re.search(r"^secrets: .*missing; run \./bootstrap\.sh --secrets", out, re.M), out
    assert "personal.env" not in out, out
    secrets_setup(clone, home)
    out = clone.check(home, "secrets").stdout
    assert re.search(
        r"^secrets: empty in work\.env: JIRA_API_TOKEN, CONFLUENCE_API_TOKEN, CONFLUENCE_URL, CONFLUENCE_USERNAME;",
        out, re.M,
    ), out
    assert len(re.findall(r"^secrets:", out, re.M)) == 1
    personal_overlay(home)
    out = clone.check(home, "secrets").stdout
    assert re.search(r"^secrets: .*personal\.env is missing", out, re.M), out
    secrets_setup(clone, home)
    work = sec(home) / "work.env"
    work.write_text(
        f"JIRA_API_TOKEN={FAKE}\nCONFLUENCE_API_TOKEN={FAKE}\nCONFLUENCE_URL={FAKE}\nCONFLUENCE_USERNAME={FAKE}\n"
    )
    out = clone.check(home, "secrets").stdout
    assert re.search(r"^secrets: empty in personal\.env: PERSONAL_ONE;", out, re.M), out
    assert re.search(r"^secrets: empty in work\.env:", out, re.M) is None
    (sec(home) / "personal.env").write_text(f"PERSONAL_ONE={FAKE}\n")
    out = clone.check(home, "secrets").stdout
    assert re.search(r"^secrets:", out, re.M) is None, out
    assert FAKE not in out
    other = clone.home("empty")
    assert re.search(r"^secrets:", clone.check(other, "secrets").stdout, re.M) is None


@pytest.mark.slow
def test_secrets_hint_flags_a_consumer_still_using_the_removed_skills_helper(sandbox_base, tmp_path):
    clone = sandbox_base.clone(tmp_path)
    home = clone.home("home")
    mcp = home / ".cursor/mcp.json"
    mcp.parent.mkdir()
    mcp.write_text('{"mcpServers":{"c3":{"args":["/Users/x/.skills/shared/credential_exec.py"]}}}\n')
    result = clone.check(home, "secrets")
    assert result.returncode == 1, result.stdout
    assert f"secrets: {mcp} still launches ~/.skills/shared/credential_exec.py" in result.stdout
    assert "FAKE" not in result.stdout
    mcp.write_text('{"mcpServers":{"c3":{"args":["/Users/x/dotfiles/skills/shared/credential_exec.py"]}}}\n')
    result = clone.check(home, "secrets")
    assert result.returncode == 0, result.stdout
    assert "credential_exec" not in result.stdout


def test_a_private_overlay_adds_names_and_a_derived_value_is_not_empty(sandbox):
    # red-first: exempt characterization of the shell suite this file replaced
    home = sandbox.home("home")
    overlay = sec(home) / "templates.d"
    overlay.mkdir(parents=True)
    (overlay / "remote.example").write_text(
        '# Token for a private service.\nREMOTE_TOKEN=\n# Header built from it.\nREMOTE_AUTH="Prefix ${REMOTE_TOKEN}"\n'
    )
    (overlay / "50-account-personal.env.example").write_text("PERSONAL_OVERLAY_TOKEN=\n")
    (overlay / "50-account-work.env.example").write_text("WORK_OVERLAY_TOKEN=\n")
    (overlay / "legacy.example").write_text("LEGACY_TOKEN=\n")
    (overlay / "legacy-npm.example").write_text("LEGACY_NPM_TOKEN=\n")
    out = sandbox.run(home, "--secrets")
    work = (sec(home) / "work.env").read_text().splitlines()
    personal = (sec(home) / "personal.env").read_text().splitlines()
    assert "PERSONAL_OVERLAY_TOKEN=" in personal and not any(line.startswith("PERSONAL_OVERLAY_TOKEN=") for line in work)
    for name in ("LEGACY_TOKEN=", "LEGACY_NPM_TOKEN=", "WORK_OVERLAY_TOKEN="):
        assert name in work
    assert not any(re.match(r"^(LEGACY_TOKEN|LEGACY_NPM_TOKEN|WORK_OVERLAY_TOKEN|REMOTE_TOKEN)=", line) for line in personal)
    assert "REMOTE_TOKEN=" in work
    assert "REMOTE_TOKEN: empty" in out
    assert "REMOTE_AUTH: set (derived)" in out
    hinted = sandbox.check(home, "secrets").stdout
    assert re.search(r"^secrets: empty in work\.env: .*REMOTE_TOKEN", hinted, re.M), hinted
    assert "REMOTE_AUTH" not in hinted
    bare = sandbox.home("bare")
    sandbox.run(bare, "--secrets")
    assert not (sec(bare) / "work.env").exists()
    assert not (sec(bare) / "personal.env").exists()


def test_a_pack_added_later_appends_its_name_and_keeps_the_value(sandbox):
    # red-first: exempt characterization of the shell suite this file replaced
    home = sandbox.home("home")
    work_overlay(home)
    sandbox.run(home, "--secrets")
    work = sec(home) / "work.env"
    with work.open("a") as handle:
        handle.write(f"JIRA_API_TOKEN={FAKE}\n")
    (sec(home) / "templates.d" / "50-late.example").write_text("# Late pack token.\nLATE_TOKEN=\n")
    preview = sandbox.run(home, "--secrets", "--dry-run")
    assert re.search(r"^append .*LATE_TOKEN", preview, re.M), preview
    assert not any(line.startswith("LATE_TOKEN=") for line in work.read_text().splitlines())
    sandbox.run(home, "--secrets")
    lines = work.read_text().splitlines()
    assert "LATE_TOKEN=" in lines
    assert "# Late pack token." in lines
    assert f"JIRA_API_TOKEN={FAKE}" in lines


def test_the_same_name_in_two_overlays_is_written_once(sandbox):
    # red-first: exempt characterization of the shell suite this file replaced
    home = sandbox.home("home")
    overlay = sec(home) / "templates.d"
    overlay.mkdir(parents=True)
    (overlay / "10-first.env.example").write_text("# First pack token.\nDUP_TOKEN=\n")
    (overlay / "20-second.env.example").write_text("# Second pack token.\nDUP_TOKEN=\nOTHER=\n")
    sandbox.run(home, "--secrets")
    lines = (sec(home) / "work.env").read_text().splitlines()
    assert sum(line.startswith("DUP_TOKEN=") for line in lines) == 1
    assert "# First pack token." in lines
    assert "OTHER=" in lines


def test_setup_never_writes_into_an_encrypted_store(phase):
    # sops signs every line, so a name appended by hand would break each later read of the store.
    box = phase("secrets", libs=("utils/lib/common.sh", "utils/lib/secrets.sh"))
    work_overlay(box.home)
    store = sec(box.home) / "work.env"
    sealed = "JIRA_API_TOKEN=ENC[AES256_GCM,data:synthetic]\nCONFLUENCE_URL=\nsops_mac=ENC[synthetic]\nsops_version=3.13.3\n"
    store.write_text(sealed)
    store.chmod(0o600)
    sec(box.home).chmod(0o700)
    result = box.run("secrets_setup")
    out = result.stdout
    assert result.returncode == 0, out
    assert store.read_text() == sealed
    assert re.search(r"^missing .*work\.env.*CONFLUENCE_API_TOKEN, CONFLUENCE_USERNAME.*secrets edit work", out, re.M), out
    assert re.search(r"^  JIRA_API_TOKEN: set$", out, re.M) and re.search(r"^  CONFLUENCE_URL: empty$", out, re.M), out
    assert "sops_" not in out, out
    assert re.search(r"^Variables .*secrets edit work, never by hand", out, re.M), out
