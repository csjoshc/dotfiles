"""What each worktree mechanism does to .agent-local/ and build output on disk.

Every test drives a real tool against a throwaway bare origin, its primary clone and a notes vault under
tmp_path, with a private git config whose excludesFile is this repo's git/ignore.
The tidy test guards this repo's git/tidy.sh.
The rest pin upstream behavior that skills/onboard/WORKTREES.md relies on: a failure after a tool upgrade
means revisit that doc, not a regression here.
Run with -s to see each checkout's state before and after.
"""

import os
import shutil
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
GIT = "git"
TREEHOUSE = shutil.which("treehouse")
UV = shutil.which("uv")
NODE = shutil.which("node")
# One entry per state class, relative to a checkout: notes link, durable files, scratch, build output.
STATE = (".agent-local/notes", ".agent-local/memory.md", ".agent-local/handoff/h.md", ".agent-local/logs/run.log",
         ".venv", "node_modules")
SEED = {
    # treehouse and Claude Code copy these ignored paths from the primary into each new worktree.
    ".worktreeinclude": ".agent-local/notes\n.agent-local/memory.md\n",
    "README": "probe\n",
    "pyproject.toml": '[project]\nname = "probe"\nversion = "0"\nrequires-python = ">=3.8"\ndependencies = []\n'
                      "\n[tool.uv]\npackage = false\n",
    # Every worktree holds a copy, so a pytest run that recursed into one would collect it twice.
    "test_probe.py": "def test_probe():\n    pass\n",
}
VAULT_FILES = ("n1.md", "sub/n2.md")


def kind(path: Path) -> str:
    if path.is_symlink():
        return "link"
    if path.is_file():
        return "file"
    if path.is_dir():
        return "dir"
    return "absent"


class World:
    """A bare origin, its primary clone and a notes vault; every tool's HOME and TMPDIR live in here too."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.primary = root / "primary"
        self.vault = root / "vault"
        self.pool = root / "pool"
        for sub in ("home", "tmp"):
            (root / sub).mkdir()
        gitconfig = root / "gitconfig"
        gitconfig.write_text("[user]\n\tname = t\n\temail = t@t\n[init]\n\tdefaultBranch = main\n"
                             f"[core]\n\texcludesFile = {REPO / 'git/ignore'}\n")
        # An allowlist, so a hook's GIT_DIR or the outer run's VIRTUAL_ENV never reaches a tool.
        self.env = {"PATH": os.environ["PATH"], "HOME": str(root / "home"), "TMPDIR": str(root / "tmp"),
                    "GIT_CONFIG_GLOBAL": str(gitconfig), "GIT_CONFIG_NOSYSTEM": "1"}
        seed = root / "seed"
        for name, text in SEED.items():
            (seed / name).parent.mkdir(parents=True, exist_ok=True)
            (seed / name).write_text(text)
        self.run(GIT, "init", "-q", seed)
        self.run(GIT, "-C", seed, "add", "-A")
        self.run(GIT, "-C", seed, "commit", "-qm", "seed")
        self.run(GIT, "clone", "-q", "--bare", seed, root / "origin.git")
        self.run(GIT, "clone", "-q", root / "origin.git", self.primary)
        for name in VAULT_FILES:
            (self.vault / name).parent.mkdir(parents=True, exist_ok=True)
            (self.vault / name).write_text("note\n")
        self.write_state(self.primary)

    def run(self, *args: object, cwd: Path | None = None, check: bool = True,
            env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        argv = [str(arg) for arg in args]
        result = subprocess.run(argv, cwd=cwd or self.root, env={**self.env, **(env or {})}, text=True,
                                capture_output=True, timeout=120)
        if check and result.returncode != 0:
            pytest.fail(f"{argv} exited {result.returncode}\n{result.stdout}{result.stderr}")
        return result

    def write_state(self, checkout: Path) -> None:
        """The notes link plus one file of each other .agent-local/ state class."""
        local = checkout / ".agent-local"
        for name in ("memory.md", "handoff/h.md", "logs/run.log"):
            (local / name).parent.mkdir(parents=True, exist_ok=True)
            (local / name).write_text(f"{name} in {checkout.name}\n")
        (local / "notes").symlink_to(self.vault)

    def worktree(self, path: Path) -> Path:
        self.run(GIT, "-C", self.primary, "worktree", "add", "-q", "-b", path.name, path)
        return path

    def lease(self) -> Path:
        """A treehouse lease from the primary; the pool and its state stay under root."""
        result = self.run(TREEHOUSE, "--root", self.pool, "get", "--lease", "--no-fetch", cwd=self.primary)
        return Path(result.stdout.strip())

    def vault_files(self) -> int:
        return sum(len(files) for _, _, files in os.walk(self.vault))

    def state(self, checkout: Path) -> str:
        """One line for assertion messages: the type of each state entry and the vault's file count."""
        kinds = " ".join(f"{name}={kind(checkout / name)}" for name in STATE)
        return f"{checkout.relative_to(self.root)}: {kinds} | vault: {self.vault_files()} files"

    def show(self, label: str, *checkouts: Path) -> None:
        for checkout in checkouts:
            print(f"{label} {self.state(checkout)}")


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    world = World(tmp_path.resolve())
    yield world
    if world.pool.exists():
        world.run(TREEHOUSE, "--root", world.pool, "return", "--all", "--force", cwd=world.primary)


@pytest.mark.parametrize("where", ["primary/.worktrees/nested", "primary/.claude/worktrees/claude", "sibling"])
def test_git_worktree_remove_and_clean_delete_agent_local_but_keep_the_vault(world: World, where: str) -> None:
    primary_before = world.state(world.primary)
    wt = world.worktree(world.root / where)
    world.show("after add:", wt)
    assert kind(wt / ".agent-local") == "absent", world.state(wt)

    world.write_state(wt)
    world.show("before clean:", wt)
    world.run(GIT, "clean", "-xdf", cwd=wt)
    world.show("after clean:", wt)
    assert kind(wt / ".agent-local") == "absent", world.state(wt)
    assert world.vault_files() == len(VAULT_FILES), world.state(wt)

    world.write_state(wt)
    world.show("before remove:", wt)
    world.run(GIT, "-C", world.primary, "worktree", "remove", wt)
    world.show("after remove:", wt, world.primary)
    assert kind(wt) == "absent", world.state(wt)
    assert world.vault_files() == len(VAULT_FILES), world.state(wt)
    assert world.state(world.primary) == primary_before


def test_tidy_keeps_a_merged_worktree_with_durable_state_and_removes_scratch(world: World) -> None:
    fake = world.root / "bin"
    fake.mkdir()
    # No merged PRs and no network, so tidy's local merge checks decide.
    (fake / "gh").write_text("#!/bin/sh\n")
    (fake / "gh").chmod(0o755)
    durable = world.worktree(world.primary / ".worktrees/durable")
    scratch = world.worktree(world.primary / ".worktrees/scratch")
    world.write_state(durable)
    (scratch / ".agent-local/logs").mkdir(parents=True)
    (scratch / ".agent-local/logs/run.log").write_text("log\n")
    (scratch / ".agent-local/notes").symlink_to(world.vault)
    for wt in (durable, scratch):
        world.run(GIT, "-C", wt, "commit", "-q", "--allow-empty", "-m", wt.name)
        world.run(GIT, "-C", wt, "push", "-q", "-u", "origin", wt.name)
        world.run(GIT, "-C", world.primary, "merge", "-q", "--no-ff", "-m", f"merge {wt.name}", wt.name)
    world.run(GIT, "-C", world.primary, "push", "-q", "origin", "main")
    world.show("before tidy:", durable, scratch)
    result = world.run(REPO / "git/tidy.sh", cwd=world.primary,
                       env={"PATH": f"{fake}:{world.env['PATH']}", "GIT_TIDY_FRESH_SECS": "0"})
    world.show("after tidy:", durable, scratch)
    keep = (f"keep {durable}: .agent-local has handoff/, memory.md; "
            f"move them to {world.primary}/.agent-local or delete them")
    assert keep in result.stdout.splitlines(), result.stdout
    assert (durable / ".agent-local/memory.md").read_text() == "memory.md in durable\n", world.state(durable)
    assert (durable / ".agent-local/handoff/h.md").read_text() == "handoff/h.md in durable\n", world.state(durable)
    assert kind(scratch) == "absent", f"{world.state(scratch)}\n{result.stdout}"
    assert world.vault_files() == len(VAULT_FILES), world.state(scratch)


@pytest.mark.parametrize("where", ["primary/.worktrees/nested", "primary/.claude/worktrees/claude", "sibling"])
def test_notes_resolve_through_the_primary_from_a_worktree_without_a_link(world: World, where: str) -> None:
    wt = world.worktree(world.root / where)
    world.show("check from:", wt)
    assert kind(wt / ".agent-local/notes") == "absent", world.state(wt)
    result = world.run("bash", REPO / "agents/notes-store-check.sh", cwd=wt, check=False)
    assert (result.returncode, result.stdout) == (0, f"{world.vault}\n"), f"{world.state(wt)}\n{result.stderr}"


@pytest.mark.skipif(not TREEHOUSE, reason="treehouse is not on PATH")
def test_notes_treehouse_slot_with_a_seeded_file_resolves_to_the_primary_vault(world: World) -> None:
    slot = world.lease()
    world.show("check from:", slot)
    assert kind(slot / ".agent-local/notes") == "file", world.state(slot)
    result = world.run("bash", REPO / "agents/notes-store-check.sh", slot, check=False)
    assert (result.returncode, result.stdout) == (0, f"{world.vault}\n"), f"{world.state(slot)}\n{result.stderr}"


@pytest.mark.skipif(not TREEHOUSE, reason="treehouse is not on PATH")
def test_treehouse_seeds_notes_as_a_file_and_return_keeps_unseeded_files(world: World) -> None:
    slot = world.lease()
    world.show("after get:", slot)
    assert kind(slot / ".agent-local/notes") == "file", world.state(slot)

    (slot / ".agent-local/handoff").mkdir()
    (slot / ".agent-local/handoff/h.md").write_text("written in the slot\n")
    world.run(TREEHOUSE, "--root", world.pool, "return", slot, cwd=world.primary)
    world.show("after return:", slot)
    again = world.lease()
    world.show("after next get:", again)
    assert again == slot, world.state(again)
    assert (again / ".agent-local/handoff/h.md").read_text() == "written in the slot\n", world.state(again)
    assert world.vault_files() == len(VAULT_FILES), world.state(again)


@pytest.mark.skipif(not UV, reason="uv is not on PATH")
def test_uv_run_builds_a_venv_in_the_worktree_it_runs_in(world: World) -> None:
    offline = {"UV_OFFLINE": "1", "UV_CACHE_DIR": str(world.root / "uv-cache"), "UV_PYTHON": sys.executable}
    prefix = ("python", "-c", "import sys; print(sys.prefix)")
    # The primary's own .venv exists first, so reusing it would print the wrong prefix.
    world.run(UV, "run", *prefix, cwd=world.primary, env=offline)
    wt = world.worktree(world.primary / ".worktrees/nested")
    world.show("before uv run:", world.primary, wt)
    assert kind(wt / ".venv") == "absent", world.state(wt)
    result = world.run(UV, "run", *prefix, cwd=wt, env=offline)
    world.show("after uv run:", wt)
    assert Path(result.stdout.strip()).resolve() == wt / ".venv", world.state(wt)


@pytest.mark.skipif(not NODE, reason="node is not on PATH")
def test_node_in_a_nested_worktree_resolves_the_primary_node_modules(world: World) -> None:
    dep = world.primary / "node_modules/probe-dep"
    dep.mkdir(parents=True)
    (dep / "package.json").write_text('{"name": "probe-dep", "main": "index.js"}\n')
    (dep / "index.js").write_text("module.exports = __filename;\n")
    nested = world.worktree(world.primary / ".worktrees/nested")
    outside = world.worktree(world.root / "sibling")
    world.show("before node:", world.primary, nested, outside)
    probe = ("-e", "console.log(require('probe-dep'))")
    found = world.run(NODE, *probe, cwd=nested)
    assert Path(found.stdout.strip()) == dep / "index.js", world.state(nested)
    missing = world.run(NODE, *probe, cwd=outside, check=False)
    world.show("after node:", nested, outside)
    assert missing.returncode != 0 and "MODULE_NOT_FOUND" in missing.stderr, \
        f"{world.state(outside)}\n{missing.stderr}"


def test_pytest_from_the_primary_collects_no_nested_worktree(world: World) -> None:
    for where in (".worktrees/nested", ".claude/worktrees/claude"):
        world.worktree(world.primary / where)
    world.show("before pytest:", world.primary)
    result = world.run(sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider",
                       cwd=world.primary)
    world.show("after pytest:", world.primary)
    collected = [line for line in result.stdout.splitlines() if "::" in line]
    assert collected == ["test_probe.py::test_probe"], f"{world.state(world.primary)}\n{result.stdout}"
