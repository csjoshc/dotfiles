from types import SimpleNamespace

import pytest
from avlib import act

pytestmark = pytest.mark.e2e


def test_request_review_uses_selected_repository(joined_page, monkeypatch):
    page, url, data = joined_page
    calls = []
    def step(project, verb, bead, harness, folder, changed, request=None):
        calls.append((project, verb, bead))
        return SimpleNamespace(done=True, said='Review started')
    monkeypatch.setattr(act, 'step', step)
    page('open', url + '/joined/')
    page('find', 'role', 'button', 'click', '--name', 'south task')
    page('wait', 'dialog')
    page('find', 'role', 'button', 'click', '--name', 'Request review')
    page('wait', '--text', 'Review started')
    assert calls == [(list(data)[1], 'review', 'same')]
