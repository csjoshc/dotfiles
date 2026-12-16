"""BOM.md names every link the per-package `links` declarations make (the shared and mac rows),
so a machine reconciled from BOM.md gets the same links."""

import json
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


@pytest.mark.pure
def test_bom_names_every_base_link_on_one_line():
    # The Mac list is the shared rows plus the mac rows, declared across the package manifests.
    pairs: list[list[str]] = []
    for fragment in sorted(REPO.glob("*/component.json")):
        links = json.loads(fragment.read_text()).get("links", {})
        pairs += links.get("shared", []) + links.get("mac", [])
    assert pairs, "no declared links found in any component.json"
    # A table row or a prose line counts, as long as both ends are code spans on the same line.
    lines = [set(re.findall(r"`([^`]+)`", line)) for line in (REPO / "BOM.md").read_text().splitlines()]
    assert [p for p in pairs if not any(set(p) <= spans for spans in lines)] == []
