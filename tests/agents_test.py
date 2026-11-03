"""The repo-owned ~/AGENTS.md link, the harness pointers through it, and the memory hook.

Every bootstrap case runs conftest.py's committed repo copy against a throwaway HOME with its stubs
and the real sync.py; nothing real is touched.
"""

import filecmp
import os
import re
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
# Each harness reads its own name for the one memory file; all of them go through ~/AGENTS.md.
POINTERS = (".codex/AGENTS.md", ".config/opencode/AGENTS.md", ".AGENTS.md")


def named(word: str, out: str) -> list[str]:
    """The destinations bootstrap.sh output names on its `word` lines (`link     <dst> -> <target>`)."""
    return sorted(re.findall(rf"^{word} +(\S+)", out, re.MULTILINE))


def points_at(link: Path) -> str | None:
    """Where `link` points, one hop and absolute; None when it is not a link."""
    if not link.is_symlink():
        return None
    return os.path.abspath(os.path.join(os.path.realpath(link.parent), os.readlink(link)))


@pytest.fixture
def master(sandbox) -> Path:
    return sandbox.repo / "agents/AGENTS.md"


def new_home(sandbox, name: str) -> Path:
    """A HOME with only ~/.local/bin. Not Sandbox.home: its ~/AGENTS.md is what these cases test."""
    home = sandbox.root / name
    (home / ".local/bin").mkdir(parents=True)
    return home


def test_the_repo_owns_a_non_empty_global_agents_file():
    assert (REPO / "agents/AGENTS.md").stat().st_size > 0


def test_a_dry_run_creates_no_agent_files_and_names_the_links(sandbox, master):
    h = new_home(sandbox, "dry")
    out = sandbox.run(h, "--dry-run")
    assert not os.path.lexists(h / "AGENTS.md")
    assert f"link     {h}/AGENTS.md -> {os.path.relpath(master, os.path.realpath(h))}" in out, out
    agents_links = [d for d in named("link", out) if d.endswith("AGENTS.md")]
    assert agents_links == sorted(str(h / p) for p in ("AGENTS.md", *POINTERS)), out


def test_a_fresh_home_links_agents_md_to_the_repo_and_every_harness_through_it(sandbox, master):
    h = new_home(sandbox, "fresh")
    sandbox.run(h)
    assert points_at(h / "AGENTS.md") == str(master)
    assert {p: points_at(h / p) for p in POINTERS} == dict.fromkeys(POINTERS, str(h / "AGENTS.md"))
    assert {p: (h / p).read_text() for p in POINTERS} == dict.fromkeys(POINTERS, master.read_text())
    assert (h / ".claude/CLAUDE.md").read_text() == f"@{h}/AGENTS.md\n"
    assert filecmp.cmp(h / "AGENTS.md", master, shallow=False)


def test_a_second_run_reports_ok_and_backs_up_nothing(sandbox):
    h = new_home(sandbox, "rerun")
    sandbox.run(h)
    out = sandbox.run(h)
    assert str(h / ".codex/AGENTS.md") in named("ok", out), out
    backups = [p for d in (h, h / ".codex", h / ".config/opencode", h / ".claude")
               for p in d.glob("*.pre-bootstrap.*") if "AGENTS" in p.name or p.name.startswith("CLAUDE")]
    assert backups == []


def test_a_real_agents_md_is_backed_up_and_an_own_claude_md_is_left_alone(sandbox, master):
    h = new_home(sandbox, "existing")
    (h / ".claude").mkdir()
    (h / "AGENTS.md").write_text("my old notes\n")
    (h / ".claude/CLAUDE.md").write_text("my own claude file\n")
    sandbox.run(h)
    assert [p.read_text() for p in h.glob("AGENTS.md.pre-bootstrap.*")] == ["my old notes\n"]
    assert points_at(h / "AGENTS.md") == str(master)
    assert (h / ".claude/CLAUDE.md").read_text() == "my own claude file\n"


def test_an_edit_through_agents_md_lands_in_the_repo_and_every_pointer(sandbox, master):
    # What the memory skill does: it writes ~/AGENTS.md, which is the repo file.
    h = new_home(sandbox, "edit")
    sandbox.run(h)
    with (h / "AGENTS.md").open("a") as f:
        f.write("<!-- harness probe -->\n")
    assert {p: "<!-- harness probe -->" in (h / p).read_text() for p in POINTERS} == dict.fromkeys(POINTERS, True)
    assert "<!-- harness probe -->" in master.read_text()


def test_skills_sync_from_the_repo_tree_without_a_second_skills_checkout(sandbox):
    h = new_home(sandbox, "skills")
    out = sandbox.run(h, "--dry-run")
    assert f"Skills: {os.path.realpath(sandbox.repo / 'skills')}" in out, out
    assert not os.path.lexists(h / ".skills")


def test_the_memory_hook_prints_the_cwd_memory_file_and_nothing_above_it(tmp_path):
    hook = REPO / "agents/memory-context.sh"
    sub = tmp_path / "sub"
    (tmp_path / ".agent-local").mkdir()
    (sub / ".agent-local").mkdir(parents=True)
    (tmp_path / ".agent-local/memory.md").write_text("parent fact\n")

    def hook_out() -> str:
        return subprocess.run(["bash", str(hook)], cwd=sub, capture_output=True, text=True,
                              timeout=30, check=True).stdout

    assert hook_out() == "", "no memory file in the cwd"
    (sub / ".agent-local/memory.md").write_text("cwd fact\n")
    out = hook_out()
    assert "cwd fact" in out and "parent fact" not in out, out
