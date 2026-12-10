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
    pytest.param("windows", "powershell syntax", 11, marks=pytest.mark.slow),
])
def test_container_suite_checks_are_units_inside_their_suite(suite, syntax, floor):
    runners: tuple[str, ...]
    if suite == "wsl":
        # Both runners in the container unit: wsl/tests/run.sh and the linux layer tests' own runner.
        runners = ("wsl/tests/run.sh", "linux/tests/run.sh")
        commands = [[str(ROOT / runner), "--list"] for runner in runners]
    elif pwsh := shutil.which("pwsh"):
        runners = ("windows/tests/run.ps1",)
        commands = [[pwsh, "-NoProfile", "-File", str(ROOT / "windows/tests/run.ps1"), "-List"]]
    else:
        pytest.skip("pwsh is needed to verify the Windows runner's actual -List output")
    # boundary reason: read the suite runners' actual platform-specific listings
    listed = [file for command in commands for file in subprocess.run(
        command, capture_output=True, text=True, timeout=60, check=True).stdout.split()]
    # red-first: exempt the loader migration preserves the registry this test reads
    config = tomllib.loads(impact.settings(ROOT) or "")
    units = [unit for unit in config["unit"] if unit.get("inside") == suite]
    # A runner unit runs through the suite's own script; a direct unit carries the extra host run of a
    # file another folder owns (a test of tests/ on Linux), so the runner need not name it.
    runner_units = [unit for unit in units if any(runner in unit.get("run", "") for runner in runners)]
    direct_units = [unit for unit in units if unit not in runner_units]
    globs = [glob for unit in runner_units for glob in unit.get("files", ())]
    assert [file for file in listed if not any(fnmatch.fnmatchcase(file, glob) for glob in globs)] == []
    assert len(listed) >= floor
    assert [unit["name"] for unit in units if "name" in unit] == [syntax]
    runner_config = {"unit": [*runner_units, *[unit for unit in units if "name" in unit]]}
    assert set(impact.units(runner_config, impact.listed(ROOT), suite)) == {*listed, syntax}
    for unit in direct_units:
        assert unit.get("files"), unit
        assert not any(runner in unit["run"] for runner in runners), unit
