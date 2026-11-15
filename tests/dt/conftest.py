"""Keep pytest tiers out of the boundary suite run by native unittest entry points."""

import pytest


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        if any(f"dt_platform_test.py::{name}::" in item.nodeid
               for name in ("ProcessBoundary", "WslReport")):
            item.add_marker(pytest.mark.slow)
