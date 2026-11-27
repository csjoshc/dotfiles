from types import SimpleNamespace

import pytest
from avlib import act

pytestmark = pytest.mark.e2e


def test_deny_uses_request_displayed_on_selected_task(joined_page, monkeypatch):
    page, url, data = joined_page
    north = next(iter(data.values()))
    north['agents'] = {'same': {'request': {'id': 'r1', 'title': 'Read logs', 'shown': 'cat logs', 'allow': 'yes', 'deny': 'no'}}}
    calls = []

    def step(project, verb, bead, harness, folder, changed, request):
        calls.append((project, verb, bead, request))
        return SimpleNamespace(done=True, said='Denied')

    monkeypatch.setattr(act, 'step', step)
    page('open', url + '/joined/')
    page('find', 'role', 'button', 'click', '--name', 'north task')
    page('wait', '--text', 'cat logs')
    page('find', 'role', 'button', 'click', '--name', 'Deny')
    page('wait', '--text', 'Denied')
    assert calls == [(next(iter(data)), 'deny', 'same', 'r1')]
