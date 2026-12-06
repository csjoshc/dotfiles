"""test-impact.toml's top units cover this repo's runner inventory: every pytest, terminal,
adapter and Vitest file belongs to one, bar the riddle wrapper the full suite runs.
"""

import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "lib/tools"))  # link-ok: base package owns the repository tooling
import impact  # noqa: E402  # link-ok: base package owns the repository tooling


@pytest.mark.slow  # every tracked file against every unit glob; over 1 s here
def test_impact_units_cover_the_repo_runner_inventory():
    # The wsl and windows --list inventories are pinned by runner_test.py.
    config = tomllib.loads((ROOT / impact.CONFIG).read_text())
    files = impact.listed(ROOT)
    top = impact.units(config, files)
    wsl = impact.units(config, files, "wsl")
    windows = impact.units(config, files, "windows")
    pytest_config = tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]["pytest"]["ini_options"]
    globs = [f"{path}/**/{pattern}" for path in pytest_config["testpaths"] for pattern in pytest_config["python_files"]]
    globs.extend(("skills/**/test_*.py", "iterm2/tests/*_test.*", "wezterm/tests/*_test.*", "wezterm/omp/e2e_test.py",
                  "wezterm/opencode/test.mjs", "wezterm/omp/notify_test.mjs", "av/web/src/**/*.test.*",
                  "skills/hooks/adapters/omp/*.test.ts", "skills/hooks/adapters/opencode/*.test.ts"))
    wrappers = {"tests/av/riddle/riddle_components_test.py"}
    assert {name for name in files if any(impact.match(name, glob) for glob in globs)} - top.keys() == wrappers
    assert set(config.get("inputs", ())) <= top.keys() | wsl.keys() | windows.keys()
