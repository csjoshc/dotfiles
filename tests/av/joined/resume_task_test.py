from types import SimpleNamespace

import pytest
from avlib import act

pytestmark = pytest.mark.e2e


@pytest.mark.parametrize(('label', 'verb'), [('Resume agent', 'resume'), ('Retry agent', 'try_again'), ('Reopen task', 'reopen')])
def test_resume_and_retry_use_selected_task(joined_page, monkeypatch, label, verb):
    page, url, data = joined_page
    calls = []

    def step(project, action, bead, harness, folder, changed, request=None):
        calls.append((project, action, bead))
        return SimpleNamespace(done=True, said='Agent resumed')

    monkeypatch.setattr(act, 'step', step)
    page('open', url + '/joined/')
    page('find', 'role', 'button', 'click', '--name', 'south task')
    page('wait', 'dialog')
    page('find', 'role', 'button', 'click', '--name', label)
    page('wait', '--text', 'Agent resumed')
    assert calls == [(list(data)[1], verb, 'same')]
