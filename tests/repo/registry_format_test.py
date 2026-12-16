"""Lists that many branches extend stay one entry per line and sorted, so two additions conflict
only when they sort next to each other. The rule is in skills/shared/QUALITY_RUBRIC.md.
"""

import json
import re
import shlex
import tomllib
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
ENTRY = re.compile(r'\s*"[^"\\]*",?\s*')


@pytest.mark.pure
def test_components_lists_are_one_entry_per_line_and_sorted():
    # The manifest is split: the root components.json plus one component.json per folder.
    paths = sorted(REPO.glob("*/component.json")) + [REPO / "components.json"]
    bad = []
    for path in paths:
        text = path.read_text()
        data = json.loads(text)
        lists = list(re.finditer(r'"(owns|unowned)": \[(.*?)\]', text, re.DOTALL))
        # A list the regex misses is never checked, so the match count must equal the parsed count.
        expected = ("unowned" in data) + sum("owns" in c for c in data.get("components", []))
        assert len(lists) == expected, path
        for m in lists:
            if not m[2].strip():
                continue
            lineno = text.count("\n", 0, m.start()) + 1
            where = f"{path.relative_to(REPO)}:{lineno} {m[1]}"
            lines = m[2].split("\n")
            if lines[0] or lines[-1].strip() or not all(ENTRY.fullmatch(line) for line in lines[1:-1]):
                bad.append(f"{where}: one entry per line, closing bracket on its own line")
            entries = json.loads(f"[{m[2]}]")
            if entries != sorted(entries):
                bad.append(f"{where}: not sorted")
    assert not bad, "\n".join(bad)


LINK_TABLES = ("SHARED_LINKS", "MAC_LINKS", "WSL_LINKS")


def link_table(name: str) -> list[list[str]]:
    """One table as written in the file that owns it: [source, target] rows, $HOME left unexpanded."""
    owner = "wsl/links_tables.sh" if name == "WSL_LINKS" else "utils/lib/links_tables.sh"
    block = re.search(rf"^{name}=\(\n(.*?)^\)$", (REPO / owner).read_text(), re.M | re.S)
    assert block, f"{name}=( ... ) not found in {owner}"
    return [p for line in block[1].splitlines() if (p := shlex.split(line, comments=True))]


@pytest.mark.pure
def test_base_links_are_sorted_and_platform_rows_are_partitioned():
    tables = {name: link_table(name) for name in LINK_TABLES}
    for name, rows in tables.items():
        assert all(len(row) == 2 for row in rows), f"each {name} line is one source and one target"
        assert rows == sorted(rows), f"{name} is not sorted by source, then target"
    shared_platform_rows = set(map(tuple, tables["MAC_LINKS"])) & set(map(tuple, tables["WSL_LINKS"]))
    assert not shared_platform_rows, f"rows in both platform tables belong in SHARED_LINKS: {shared_platform_rows}"


@pytest.mark.pure
def test_agents_testpaths_enumeration_matches_pyproject():
    # AGENTS.md restates pyproject's testpaths; the restatement, not the config, went stale twice.  # link-ok: restated list lives there
    config = tomllib.loads((REPO / "pyproject.toml").read_text())
    want = set(config["tool"]["pytest"]["ini_options"]["testpaths"])
    line = next(row for row in (REPO / "AGENTS.md").read_text().splitlines()
              if "runs the testpaths" in row)
    # The restated testpaths end at the semicolon; what follows names suites run by their own runners.
    got = {name.rstrip("/") for name in re.findall(r"`([^`]+/)`", line.split(";")[0])}
    assert got == want, f"AGENTS.md testpaths {sorted(got)} != pyproject {sorted(want)}"


@pytest.mark.pure
def test_pytest_discovery_excludes_files_run_directly_by_other_suites():
    suites = REPO / "tests/suites"
    bootstrap = (suites / "bootstrap.sh").read_text()
    direct = [
        name
        for script in sorted(suites.glob("*.sh"))
        for name in re.findall(r"^\s*named (tests/\S+_test\.py) ", script.read_text(), re.M)
    ]
    ignored = re.findall(r"^\s*--ignore=(tests/\S+_test\.py)\b", bootstrap, re.M)
    assert sorted(direct) == sorted(set(ignored)), f"run directly: {direct}; ignored by pytest: {ignored}"
    assert all((REPO / name).is_file() for name in ignored), "an ignored file no longer exists"
