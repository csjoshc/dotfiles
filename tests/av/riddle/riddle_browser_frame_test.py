"""The riddle layout's frame in a real Chrome: the built client starts on a riddle note's page, reads the
note's thoughts into its store, and hears a thought the agent says while the page is open."""

import pytest
from riddle_browser_support import AGENT_BROWSER

pytest_plugins = ("riddle_browser_support",)  # the fixtures: the built client, the server, the note in a browser
pytestmark = [pytest.mark.e2e, pytest.mark.skipif(not AGENT_BROWSER, reason="missing: agent-browser")]


def test_the_layout_starts_and_the_side_panel_is_not_shown(riddle):
    riddle.open()
    assert riddle.js('getComputedStyle(document.querySelector("#av-panel")).display') == "none"
    assert riddle.js('["setup","margin","marks","menu","bar"].every((n) => document.getElementById("rd-" + n))') is True
    assert "Search rewrite" in riddle.js('document.querySelector(".av-doc").innerText')
