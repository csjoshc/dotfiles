"""utils/config/skillshare.yaml names the skill roots skillshare links ~/dotfiles/skills into.

The file is flat, so a regex reads it (PyYAML is not a dependency). The dry-run test runs the real
binary against a throwaway HOME when it is on PATH and checks it plans the same roots and writes
nothing into them.
"""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
CONFIG = REPO / "utils/config/skillshare.yaml"
SKILLSHARE = shutil.which("skillshare")
# One root per tool, each the directory its loader reads (skills/shared/SYMLINK_MAP.md).
ROOTS = {
    "claude": "~/.claude/skills",
    "codex": "~/.codex/skills",
    "copilot": "~/.copilot/skills",
    "cursor": "~/.cursor/skills",
    "devin": "~/.config/devin/skills",
    "omp": "~/.omp/agent/skills",
    "opencode": "~/.config/opencode/skills",
    "universal": "~/.agents/skills",
}


def without_comments(text: str) -> str:
    return re.sub(r"^\s*#.*\n", "", text, flags=re.M)


def targets(text: str) -> dict[str, str]:
    """Target name -> skills path from the `targets:` block, which holds nothing but that shape."""
    block = re.search(r"^targets:\n(.*?)(?=^\S|\Z)", text, re.M | re.S)
    assert block, "no targets: block"
    return dict(re.findall(r"^  (\w+):\n    skills:\n      path: (\S+)\n", block[1], re.M))


@pytest.mark.pure
def test_config_names_the_eight_roots():
    text = without_comments(CONFIG.read_text())
    found = targets(text)
    assert found == ROOTS
    # `~`, not an absolute home, so one file serves Mac, WSL and Windows.
    assert [p for p in found.values() if not p.startswith("~/")] == []
    assert re.search(r"^mode: merge$", text, re.M), "mode must be merge: one link per skill, local entries kept"
    # No agents source: `skillshare init` would add one pointing at ~/dotfiles/agents.
    assert not re.search(r"^\s*agents:", text, re.M)


@pytest.mark.e2e
@pytest.mark.skipif(SKILLSHARE is None, reason="missing: skillshare")
def test_dry_run_plans_the_eight_targets(tmp_path: Path):
    assert SKILLSHARE is not None
    home = tmp_path / "home"
    (home / "dotfiles").mkdir(parents=True)
    (home / "dotfiles/skills").symlink_to(REPO / "skills")
    roots = [home / path.removeprefix("~/") for path in ROOTS.values()]
    for root in roots:
        root.mkdir(parents=True)
    env = {**os.environ, "HOME": str(home), "SKILLSHARE_CONFIG": str(CONFIG), "SKILLSHARE_HEADLESS": "1"}
    # From the repo root, where bootstrap and dt run, and without -g: skillshare treats a <cwd>/skillshare/ dir as
    # its project config, which is why the file lives under utils/config/.
    run = subprocess.run([SKILLSHARE, "sync", "--dry-run", "--json"], cwd=REPO, env=env, capture_output=True,
                         text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    plan = json.loads(run.stdout)
    assert plan["dry_run"] is True
    assert plan["targets"] == len(ROOTS)
    assert sorted(d["name"] for d in plan["details"]) == sorted(ROOTS)
    assert [root for root in roots if any(root.iterdir())] == [], "a dry run wrote into a target"
