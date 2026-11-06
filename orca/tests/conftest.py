import os

import pytest


@pytest.fixture(autouse=True)
def isolate_terminal_routing(monkeypatch):
    for key in os.environ:
        if key in {"TMUX", "TERM_PROGRAM", "TERM_PROGRAM_VERSION"} or key.startswith(
            ("TMUX_", "WEZTERM_", "ORCA_", "ITERM_", "ITERM2_", "WARP_")
        ):
            monkeypatch.delenv(key)
