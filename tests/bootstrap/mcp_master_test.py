"""The private MCP master, in-process, then two bootstrap.sh runs for its wiring.

In the sandbox copy, mcp_sync.py is a stub that records its argv, and conftest.py's skillshare stub
records what utils/lib/skills.sh asks of it. Nothing real is touched.
The module under test is lib/shell/mcp_seed.py."""  # link-ok: base package owns the shared shell library

import importlib.util
import json
import os
import stat
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("mcp_seed", REPO / "lib/shell/mcp_seed.py")
assert SPEC is not None and SPEC.loader is not None
mcp_seed = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mcp_seed)


TEMPLATE = (
    '{"_readme":"Starter example", "mcpServers":{"example":{"command":"example", "enabled":true},'
    '"disabled":{"command":"other", "enabled":false}}}\n'
)
# The starter for TEMPLATE, less its _readme: every example kept but disabled, and no live server.
STARTER = {
    "_exampleServers": {"example": {"command": "example", "enabled": False},
                        "disabled": {"command": "other", "enabled": False}},
    "mcpServers": {},
}
MCP = """import json, os, sys
from pathlib import Path
home = Path(os.environ['HOME'])
json.loads((home / '.secrets/mcp.json').read_text())
(home / 'mcp-call').write_text(' '.join(sys.argv[1:]))
"""


def mode(path: Path) -> str:
    return oct(stat.S_IMODE(path.stat().st_mode))


def starter(master: Path) -> dict:
    data = json.loads(master.read_text())
    assert data.pop("_readme").startswith("Starter example"), data
    return data


@pytest.fixture(autouse=True)
def umask():
    """seed() sets the process umask for good, so each test starts at 022 and puts the old one back."""
    old = os.umask(0o022)
    yield
    os.umask(old)


@pytest.fixture
def template(tmp_path: Path) -> Path:
    path = tmp_path / "mcp.example.json"
    path.write_text(TEMPLATE)
    return path


@pytest.mark.pure
def test_a_dry_run_previews_the_starter_and_writes_nothing(tmp_path, template):
    master = tmp_path / "home/.secrets/mcp.json"
    message = mcp_seed.seed(template, master, dry_run=True)
    assert message == f"[dry-run] create {master} (700 directory, 600 file) from {template}"
    assert not (tmp_path / "home").exists()


@pytest.mark.slow
@pytest.mark.pure
def test_the_starter_keeps_the_examples_disabled_and_serves_nothing(tmp_path, template):
    master = tmp_path / ".secrets/mcp.json"
    message = mcp_seed.seed(template, master)
    assert message == f"create   {master} from {template} (empty server list; examples saved separately)"
    assert starter(master) == STARTER


@pytest.mark.slow
@pytest.mark.pure
def test_the_starter_and_its_directory_are_private(tmp_path, template):
    master = tmp_path / ".secrets/mcp.json"
    mcp_seed.seed(template, master)
    assert (mode(master.parent), mode(master)) == ("0o700", "0o600")


@pytest.mark.slow
@pytest.mark.pure
def test_an_existing_config_keeps_its_bytes_and_mode(tmp_path, template):
    master = tmp_path / ".secrets/mcp.json"
    master.parent.mkdir()
    body = '{"mcpServers":{"mine":{"command":"mine","enabled":true}}}\n'
    master.write_text(body)
    master.chmod(0o640)
    assert mcp_seed.seed(template, master) == ""
    assert (master.read_text(), mode(master)) == (body, "0o640")


@pytest.mark.slow
@pytest.mark.pure
def test_a_dangling_config_link_is_kept_and_reported(tmp_path, template, capsys):
    # main() is what bootstrap.sh runs; its exit status is what marks the run incomplete.
    master = tmp_path / ".secrets/mcp.json"
    master.parent.mkdir()
    master.symlink_to(tmp_path / "missing-config")
    assert mcp_seed.main([str(template), str(master)]) == 1
    assert capsys.readouterr() == ("", f"{master} is not a regular config file; left untouched\n")
    assert master.is_symlink()
    assert not (tmp_path / "missing-config").exists()


def stub_sync(sandbox) -> None:
    sandbox.commit({"skills/sync/references/mcp.example.json": TEMPLATE, "skills/sync/mcp_sync.py": MCP})


def skillshare_calls(home: Path) -> list[str]:
    """Each argv the skillshare stub saw, in order."""
    return (home / "skillshare-calls").read_text().splitlines()


@pytest.mark.slow
def test_a_run_seeds_the_master_from_the_template_and_installs_skills(sandbox):
    stub_sync(sandbox)
    home = sandbox.home("fresh")
    out = sandbox.run(home)
    master = home / ".secrets/mcp.json"
    assert f"create   {master} from {sandbox.repo / 'skills/sync/references/mcp.example.json'} " in out, out
    assert starter(master) == STARTER
    # A fresh machine: the pinned skill is installed, then the roots are synced; native MCP bindings are
    # left to reconciliation. The closing dt up --record only reads: its checks call diff.
    calls = skillshare_calls(home)
    assert calls[:2] == ["install -g", "sync -g"] and set(calls[2:]) <= {"diff -g --json"}, calls
    assert not (home / "mcp-call").exists()


@pytest.mark.slow
def test_a_dry_run_previews_the_master_and_the_skill_sync(sandbox):
    stub_sync(sandbox)
    home = sandbox.home("dry")
    out = sandbox.run(home, "--dry-run")
    assert f"[dry-run] create {home / '.secrets/mcp.json'} " in out, out
    assert not (home / ".secrets").exists()
    assert skillshare_calls(home) == ["sync -g --dry-run"]
    assert not (home / "mcp-call").exists()


@pytest.mark.slow
def test_a_dangling_master_link_marks_the_run_incomplete(sandbox):
    stub_sync(sandbox)
    home = sandbox.home("dangling")
    master = home / ".secrets/mcp.json"
    master.parent.mkdir()
    master.symlink_to(home / "missing-config")
    result = sandbox.result(home)
    assert result.returncode == 1, result.stdout
    assert f"WARN     sync: {master} is not a regular config file; left untouched" in result.stdout
    assert master.is_symlink() and not (home / "missing-config").exists()
