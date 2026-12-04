"""fresh/init.ts switches between themes this repo ships, without writing the linked config.json."""

import json
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
INIT = (REPO / "fresh/init.ts").read_text()


@pytest.mark.pure
def test_init_themes_exist_and_config_falls_back_to_one():
    names = set(re.findall(r'"(catppuccin-\w+)"', INIT))
    shipped = {p.stem for p in (REPO / "fresh/themes").glob("*.json")}
    assert names == shipped
    # The static theme is what --no-init and --safe show, and what a light-mode launch shows first.
    assert json.loads((REPO / "fresh/config.json").read_text())["theme"] == "catppuccin-mocha.json"


@pytest.mark.slow
@pytest.mark.pure
def test_init_sets_the_theme_for_the_session_only():
    # applyTheme saves the theme into config.json, the repo file through its link.
    assert "editor.applyTheme(" not in INIT
    assert 'setSetting("theme"' in INIT
