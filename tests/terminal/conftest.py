"""Tier marks for tests here that cannot import pytest: CI runs them as `python3 -B -I <file>` without it."""

from pathlib import Path

import pytest

HERE = Path(__file__).parent
# Starts a real tmux server per config.
E2E = {("tmux_conf_test.py", "test_every_config_parses")}


# tryfirst: before -m deselects.
@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        if item.path.parent == HERE and (item.path.name, item.name) in E2E:
            item.add_marker(pytest.mark.e2e)
