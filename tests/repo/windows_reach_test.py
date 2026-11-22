"""A path the WezTerm config builds with `..` is lexical on Windows: `..` is collapsed before the config junction
is followed, so the path lands beside the junction, in %USERPROFILE%\\.config, and not in the checkout.
windows/install-wezterm.ps1 links each folder such a path names; herdr/ had no link and WezTerm refused to start."""
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
LITERAL = re.compile(r'"((?:\\.|[^"\\\n])*)"|\'((?:\\.|[^\'\\\n])*)\'')


def climbs() -> dict[str, str]:
    """The folder each `..` path in the config's Lua names after its last `..`, and where that path is."""
    found: dict[str, str] = {}
    for path in sorted((REPO / "wezterm").rglob("*.lua")):
        if "tests" in path.parts or path.name == "local.lua":  # local.lua is this machine's own, untracked
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if line.lstrip().startswith("--"):
                continue
            for match in LITERAL.finditer(line):
                parts = re.split(r"[/\\]+", match.group(1) or match.group(2) or "")
                if ".." in parts:
                    after = parts[len(parts) - parts[::-1].index(".."):]
                    found.setdefault(after[0] if after else "", f"{path.relative_to(REPO)}:{number}")
    return found


def linked() -> set[str]:
    match = re.search(r"^\$siblings = (.+)$", (REPO / "windows/install-wezterm.ps1").read_text(encoding="utf-8"), re.M)
    assert match, "windows/install-wezterm.ps1 no longer lists its sibling junctions in $siblings"
    return set(re.findall(r"'([^']+)'", match.group(1)))


@pytest.mark.pure
def test_every_folder_the_config_climbs_to_has_a_junction_and_no_junction_is_unused():
    found = climbs()
    assert "herdr" in found  # the scan still sees wezterm/lib/herdr_frontend.lua
    assert set(found) == linked(), (
        "on Windows a `..` path lands in %USERPROFILE%\\.config\\<folder>: $siblings in windows/install-wezterm.ps1 "
        f"lists exactly the folders the Lua climbs to, which are {found}")
    assert all((REPO / name).is_dir() for name in linked())
