"""BOM.md names every link utils/lib/links.sh makes, so a machine reconciled from BOM.md gets the same links."""

import re
import shlex
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


@pytest.mark.pure
def test_bom_names_every_base_link_on_one_line():
    block = re.search(r"^BASE_LINKS=\(\n(.*?)^\)$", (REPO / "utils/lib/links.sh").read_text(), re.M | re.S)
    assert block, "BASE_LINKS=( ... ) not found in utils/lib/links.sh"
    pairs = [p for line in block[1].replace('"$HOME/', '"~/').splitlines() if (p := shlex.split(line, comments=True))]
    # A table row or a prose line counts, as long as both ends are code spans on the same line.
    lines = [set(re.findall(r"`([^`]+)`", line)) for line in (REPO / "BOM.md").read_text().splitlines()]
    assert [p for p in pairs if not any(set(p) <= spans for spans in lines)] == []
