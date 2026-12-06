"""Every check a container suite runs is a unit in test-impact.toml, so a scoped run covers it.

runner_test.py stays about tests/run.sh's result reporting; this one reads the suites' own --list
output and the registry. The linux layer tests added a second runner to the wsl container unit.
"""
import fnmatch
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "lib/tools"))  # link-ok: base package owns the repository tooling
import impact  # noqa: E402  # link-ok: base package owns the repository tooling


@pytest.mark.parametrize(("suite", "syntax", "floor"), [
    ("wsl", "shell syntax", 41),
    pytest.param("windows", "powershell syntax", 13, marks=pytest.mark.slow),
])
def test_container_suite_checks_are_units_inside_their_suite(suite, syntax, floor):
    if suite == "wsl":
        # Both runners in the container unit: wsl/tests/run.sh and the linux layer tests' own runner.
        runners = ("wsl/tests/run.sh", "linux/tests/run.sh")
        commands = [[str(ROOT / runner), "--list"] for runner in runners]
    elif pwsh := shutil.which("pwsh"):
        commands = [[pwsh, "-NoProfile", "-File", str(ROOT / "windows/tests/run.ps1"), "-List"]]
    else:
        pytest.skip("pwsh is needed to verify the Windows runner's actual -List output")
    # boundary reason: read the suite runners' actual platform-specific listings
    listed = [file for command in commands for file in subprocess.run(
        command, capture_output=True, text=True, timeout=60, check=True).stdout.split()]
    config = tomllib.loads((ROOT / "tests/test-impact.toml").read_text())
    units = [unit for unit in config["unit"] if unit.get("inside") == suite]
    globs = [glob for unit in units for glob in unit.get("files", ())]
    assert [file for file in listed if not any(fnmatch.fnmatchcase(file, glob) for glob in globs)] == []
    assert len(listed) >= floor
    assert [unit["name"] for unit in units if "name" in unit] == [syntax]
    assert set(impact.units(config, impact.listed(ROOT), suite)) == {*listed, syntax}
