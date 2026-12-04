"""The app the transport tests talk to. `fixture_upstream` is imported inside the fixture: every file in
this directory loads this one, and test-impact reruns them when a file they loaded changes."""

import pytest


@pytest.fixture()
def upstream():
    import fixture_upstream

    with fixture_upstream.Upstream() as app:
        yield app
