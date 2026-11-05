"""Keep pytest tiers out of the boundary suite run by native unittest entry points."""

import pytest


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        if item.nodeid.endswith(
            "dt_platform_test.py::ProcessBoundary::test_timeout_terminates_child_and_descendant"
        ):
            item.add_marker(pytest.mark.slow)
