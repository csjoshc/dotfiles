"""Lists that many branches extend stay one entry per line and sorted, so two additions conflict
only when they sort next to each other. The rule is in skills/shared/QUALITY_RUBRIC.md.
"""

import json
import re
import shlex
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ENTRY = re.compile(r'\s*"[^"\\]*",?\s*')


def test_components_lists_are_one_entry_per_line_and_sorted():
    text = (REPO / "components.json").read_text()
    data = json.loads(text)
    lists = list(re.finditer(r'"(owns|unowned)": \[(.*?)\]', text, re.DOTALL))
    # A list the regex misses is never checked, so the match count must equal the parsed count.
    assert len(lists) == 1 + sum("owns" in c for c in data["components"])
    bad = []
    for m in lists:
        if not m[2].strip():
            continue
        lineno = text.count("\n", 0, m.start()) + 1
        where = f"components.json:{lineno} {m[1]}"
        lines = m[2].split("\n")
        if lines[0] or lines[-1].strip() or not all(ENTRY.fullmatch(line) for line in lines[1:-1]):
            bad.append(f"{where}: one entry per line, closing bracket on its own line")
        entries = json.loads(f"[{m[2]}]")
        if entries != sorted(entries):
            bad.append(f"{where}: not sorted")
    assert not bad, "\n".join(bad)


def test_base_links_are_one_pair_per_line_sorted_by_source():
    block = re.search(r"^BASE_LINKS=\(\n(.*?)^\)$", (REPO / "utils/lib/links.sh").read_text(), re.M | re.S)
    assert block, "BASE_LINKS=( ... ) not found in utils/lib/links.sh"
    pairs = [p for line in block[1].splitlines() if (p := shlex.split(line, comments=True))]
    assert all(len(p) == 2 for p in pairs), "each BASE_LINKS line is one source and one target"
    assert pairs == sorted(pairs), "BASE_LINKS is not sorted by source, then target"


def test_run_sh_discovers_pytest_files_and_runs_each_once():
    text = (REPO / "tests/run.sh").read_text()
    code = [line for line in text.splitlines() if not line.lstrip().startswith("#")]
    listed = [line for line in code if re.search(r"\bpytest\b", line) and re.search(r"\w+_test\.py\b", line)]
    assert not listed, f"a pytest line names its files; let pyproject.toml testpaths find them: {listed}"
    # A file another suite runs by name is ignored by discovery, or it runs twice; an ignored file
    # nobody runs by name runs nowhere.
    ignored = set(re.findall(r"--ignore=tests/(\w+_test\.py)", text))
    by_name = set(re.findall(r"\$(?:here|repo/tests)/(\w+_test\.py)", "\n".join(code)))
    assert by_name == ignored, f"run by name: {sorted(by_name)}; ignored by discovery: {sorted(ignored)}"
    assert all((REPO / "tests" / f).is_file() for f in ignored), "an ignored file no longer exists"
