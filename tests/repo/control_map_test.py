"""The clean-code tool inventory cannot rot: every hook and gate script has its row.

`skills/controls/CONTROL_MAP.md` lists, by property, the tools that automate decoupling,
blast-radius control and testability. A new pre-commit hook or `lib/tools/` script that lands
without a row would silently fall out of that inventory - the failure mode of every stored
registry in this repo - so this test fails until the row exists. Skills carry no row
requirement: they are procedures, listed where they carry one.
"""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CONTROL_MAP = ROOT / "skills" / "controls" / "CONTROL_MAP.md"  # link-ok: the inventory completeness test reads the map it checks


@pytest.mark.pure
def test_every_hook_and_gate_script_has_a_row_in_the_control_map():
    text = CONTROL_MAP.read_text()
    config = (ROOT / ".pre-commit-config.yaml").read_text()
    hook_ids = re.findall(r"^\s+- id: (\S+)", config, re.M)
    assert hook_ids, "no hook ids parsed from .pre-commit-config.yaml"
    missing = [hook for hook in hook_ids if f"`{hook}`" not in text]
    scripts = sorted(path.stem for path in (ROOT / "lib/tools").glob("*.py"))  # scan-ok: the inventory is every lib/tools script by definition
    assert scripts, "no lib/tools scripts found"
    missing += [script for script in scripts if f"{script}.py" not in text]
    assert missing == [], f"tools with no row in CONTROL_MAP.md: {missing}"


@pytest.mark.pure
def test_the_project_standards_point_at_the_control_map():
    assert "CONTROL_MAP" in (ROOT / "STANDARDS.md").read_text()  # link-ok: the pointer from project standards to the map is part of the contract
