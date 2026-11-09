"""notes-store-check inside a real treehouse slot, where the notes link arrives as a seeded text file.

The test drives treehouse against a throwaway bare origin, its primary clone and a notes vault under
tmp_path, with a private git config whose excludesFile is this repo's git/ignore.
Unit tests for notes-store-check are in notes_store_test.py and git/tidy.py's in tests/git/tidy_test.py.
"""

import os
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
GIT = "git"
TREEHOUSE = shutil.which("treehouse")
SEED = {
    # treehouse copies these ignored paths from the primary into each new worktree.
    ".worktreeinclude": ".agent-local/notes\n.agent-local/memory.md\n",
    "README": "probe\n",
}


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
        seed.mkdir()
        for name, text in SEED.items():
            (seed / name).write_text(text)
        self.run(GIT, "init", "-q", seed)
        self.run(GIT, "-C", seed, "add", "-A")
        self.run(GIT, "-C", seed, "commit", "-qm", "seed")
        self.run(GIT, "clone", "-q", "--bare", seed, root / "origin.git")
        self.run(GIT, "clone", "-q", root / "origin.git", self.primary)
        self.vault.mkdir()
        (self.vault / "n1.md").write_text("note\n")
        local = self.primary / ".agent-local"
        local.mkdir()
        (local / "memory.md").write_text("memory\n")
        (local / "notes").symlink_to(self.vault)

    def run(self, *args: object, cwd: Path | None = None, check: bool = True) -> subprocess.CompletedProcess[str]:
        argv = [str(arg) for arg in args]
        result = subprocess.run(argv, cwd=cwd or self.root, env=self.env, text=True, capture_output=True,
                                timeout=120)
        if check and result.returncode != 0:
            pytest.fail(f"{argv} exited {result.returncode}\n{result.stdout}{result.stderr}")
        return result

    def lease(self) -> Path:
        """A treehouse lease from the primary; the pool and its state stay under root."""
        result = self.run(TREEHOUSE, "--root", self.pool, "get", "--lease", "--no-fetch", cwd=self.primary)
        return Path(result.stdout.strip())


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    world = World(tmp_path.resolve())
    yield world
    if world.pool.exists():
        world.run(TREEHOUSE, "--root", world.pool, "return", "--all", "--force", cwd=world.primary)


@pytest.mark.e2e
@pytest.mark.skipif(not TREEHOUSE, reason="treehouse is not on PATH")
def test_notes_treehouse_slot_with_a_seeded_file_resolves_to_the_primary_vault(world: World) -> None:
    slot = world.lease()
    notes = slot / ".agent-local/notes"
    assert notes.is_file() and not notes.is_symlink(), "treehouse no longer seeds the link as a file"
    result = world.run("bash", REPO / "utils/bin/notes-store-check.sh", slot, check=False)
    assert (result.returncode, result.stdout) == (0, f"{world.vault}\n"), result.stderr
