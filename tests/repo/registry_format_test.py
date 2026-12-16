"""Lists that many branches extend stay one entry per line and sorted, so two additions conflict
only when they sort next to each other. The rule is in skills/shared/QUALITY_RUBRIC.md.
"""

import json
import re
import tomllib
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
ENTRY = re.compile(r'\s*"[^"\\]*",?\s*')
ROW = re.compile(r'\s*\["[^"]+", "[^"]+"\],?\s*')
PARTITIONS = ("shared", "mac", "wsl", "native")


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


def _sort_key(row: list[str]) -> tuple[str, str]:
    # A home source expands to $HOME/... at load, which sorts before every repo-relative source.
    src = "$HOME/" + row[0][2:] if row[0].startswith("~/") else row[0]
    return (src, row[1])


def generated_links() -> dict[str, list[tuple[str, str]]]:
    """Every declared link row by partition, read from the per-package manifests.

    Replaces parsing the old central shell tables: the manifests are the declarations now, and
    lib/shell/links.sh regenerates these rows for the installs. One row per line is load-bearing:
    the shell reader is line-based, so a row split over lines would silently vanish.
    """
    generated: dict[str, list[tuple[str, str]]] = {name: [] for name in PARTITIONS}
    for path in sorted(REPO.glob("*/component.json")):
        package = path.parent.name
        links = json.loads(path.read_text()).get("links", {})
        assert set(links) <= set(PARTITIONS), f"{path}: unknown links partition {sorted(links)}"
        text_rows = len(re.findall(r'^\s*\["[^"]+", "[^"]+"\]', path.read_text(), re.M))
        declared = sum(len(rows) for rows in links.values())
        assert text_rows == declared, f"{path}: one links row per line"
        for partition, rows in links.items():
            assert all(len(row) == 2 for row in rows), f"{path} {partition}: each row is source and target"
            assert rows == sorted(rows, key=_sort_key), f"{path} {partition}: rows not sorted"
            for src, dst in rows:
                assert dst.startswith("~/"), f"{path} {partition}: target {dst} is not a home path"
                assert src.startswith("~/") or src.startswith(f"{package}/"), \
                    f"{path} {partition}: source {src} is not declared by its own package"
            generated[partition] += [tuple(row) for row in rows]
    return generated


@pytest.mark.pure
def test_declared_links_are_sorted_partitioned_and_intra_package():
    generated = generated_links()
    counts = {"shared": 30, "mac": 11, "wsl": 15, "native": 2}
    assert {name: len(rows) for name, rows in generated.items()} == counts
    for name, rows in generated.items():
        assert len(rows) == len(set(rows)), f"{name}: a row is declared twice"
    shared_platform_rows = set(generated["mac"]) & set(generated["wsl"])
    assert not shared_platform_rows, \
        f"rows in both the mac and wsl partitions belong in shared: {shared_platform_rows}"
    # The combinations installs actually load: no exact duplicate row (the loader dedupes, but a
    # duplicated declaration belongs in one partition) and no target claimed by two sources.
    for combo in (("shared", "mac"), ("shared", "wsl"), ("shared", "native")):
        rows = [row for name in combo for row in generated[name]]
        assert len(rows) == len(set(rows)), f"{'+'.join(combo)}: a row is declared twice"
        targets = [dst for _, dst in rows]
        assert len(targets) == len(set(targets)), f"{'+'.join(combo)}: two sources claim one target"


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
