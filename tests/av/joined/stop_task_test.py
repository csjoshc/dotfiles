from types import SimpleNamespace

import pytest
from avlib import act

pytestmark = pytest.mark.e2e


def test_stop_runs_for_selected_task(joined_page, monkeypatch):
    page, url, data = joined_page
    calls = []

    def step(project, verb, bead, harness, folder, changed, request=None):
        calls.append((project, verb, bead))
        return SimpleNamespace(done=True, said='Stopped')

    monkeypatch.setattr(act, 'step', step)
    page('open', url + '/joined/')
    page('find', 'role', 'button', 'click', '--name', 'north task')
    page('wait', 'dialog')
    page('find', 'role', 'button', 'click', '--name', 'Stop agent')
    page('find', 'role', 'button', 'click', '--name', 'Confirm stop')
    page('wait', '--text', 'Stopped')
    assert calls == [(next(iter(data)), 'stop', 'same')]
