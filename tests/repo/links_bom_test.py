"""BOM.md names every link the links_tables.sh tables make, so a machine reconciled from BOM.md gets the same links."""

import re
import shlex
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


@pytest.mark.pure
def test_bom_names_every_base_link_on_one_line():
    # BASE_LINKS, the Mac list, is these two tables.
    text = (REPO / "utils/lib/links_tables.sh").read_text()
    blocks = [re.search(rf"^{name}=\(\n(.*?)^\)$", text, re.M | re.S) for name in ("SHARED_LINKS", "MAC_LINKS")]
    assert all(blocks), "SHARED_LINKS=( ... ) or MAC_LINKS=( ... ) not found in links_tables.sh"
    rows = "".join(b[1] for b in blocks if b)
    pairs = [p for line in rows.replace('"$HOME/', '"~/').splitlines() if (p := shlex.split(line, comments=True))]
    # A table row or a prose line counts, as long as both ends are code spans on the same line.
    lines = [set(re.findall(r"`([^`]+)`", line)) for line in (REPO / "BOM.md").read_text().splitlines()]
    assert [p for p in pairs if not any(set(p) <= spans for spans in lines)] == []
