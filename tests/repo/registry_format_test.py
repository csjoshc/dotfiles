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
    """One table in utils/lib/links.sh as written: [source, target] rows, $HOME left unexpanded."""
    block = re.search(rf"^{name}=\(\n(.*?)^\)$", (REPO / "utils/lib/links.sh").read_text(), re.M | re.S)
    assert block, f"{name}=( ... ) not found in utils/lib/links.sh"
    return [p for line in block[1].splitlines() if (p := shlex.split(line, comments=True))]


# def test_base_links_are_sorted():
#     for name in LINK_TABLES:
#         pairs = link_table(name)
#         assert all(len(p) == 2 for p in pairs), f"each {name} line is one source and one target"
#         assert pairs == sorted(pairs), f"{name} is not sorted by source, then target"


# def test_link_tables_partition_rows():
#     shared, mac, wsl = (link_table(name) for name in LINK_TABLES)
#     assert [p for p in mac if p in wsl] == [], "a row in MAC_LINKS and WSL_LINKS belongs in SHARED_LINKS"
#     # Both installs build their lists from the tables: the Mac's BASE_LINKS and WSL's wsl_base_links.
#     script = ('REPO=$1; . "$REPO/utils/lib/common.sh"; . "$REPO/linux/wsl/shell.sh"; wsl_base_links\n'
#               'for ((i=0; i<${#BASE_LINKS[@]}; i+=2)); do abs_src "${BASE_LINKS[i]}"; printf "mac\\0%s\\0%s\\0" "$REPLY" "${BASE_LINKS[i+1]}"; done\n'
#               'printf "wsl\\0%s\\0%s\\0" "${WSL_BASE_LINKS[@]}"\n')
#     out = subprocess.run(["bash", "-c", script, "test", str(REPO)], env={**os.environ, "HOME": "/home/u"},
#                          capture_output=True, text=True, check=True).stdout.split("\0")[:-1]
#     built: dict[str, list[tuple[str, str]]] = {"mac": [], "wsl": []}
#     for i in range(0, len(out), 3):
#         built[out[i]].append((out[i + 1], out[i + 2]))
#
#     def absolute(rows: list[list[str]]) -> list[tuple[str, str]]:
#         def one(path: str) -> str:
#             path = path.replace("$HOME", "/home/u")
#             return path if path.startswith("/") else f"{REPO}/{path}"
#         return sorted((one(s), one(d)) for s, d in rows)
#
#     assert sorted(built["mac"]) == absolute(shared + mac)
#     assert sorted(built["wsl"]) == absolute(shared + wsl)


# def test_run_sh_discovers_pytest_files_and_runs_each_once():
#     text = (REPO / "tests/run.sh").read_text()
#     code = [line for line in text.splitlines() if not line.lstrip().startswith("#")]
#     listed = [line for line in code if re.search(r"\bpytest\b", line) and re.search(r"\w+_test\.py\b", line)]
#     assert not listed, f"a pytest line names its files; let pyproject.toml testpaths find them: {listed}"
#     # A file another suite runs by name is ignored by discovery, or it runs twice; an ignored file
#     # nobody runs by name runs nowhere.
#     ignored = set(re.findall(r"--ignore=tests/(\w+_test\.py)", text))
#     by_name = set(re.findall(r"\$(?:here|repo/tests)/(\w+_test\.py)", "\n".join(code)))
#     assert by_name == ignored, f"run by name: {sorted(by_name)}; ignored by discovery: {sorted(ignored)}"
#     assert all((REPO / "tests" / f).is_file() for f in ignored), "an ignored file no longer exists"
