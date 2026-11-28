from types import SimpleNamespace

import pytest
from avlib import act

pytestmark = pytest.mark.e2e


def test_terminal_handoff_shows_command_and_take_back(joined_page, monkeypatch):
    page, url, data = joined_page
    calls = []

    def step(project, action, bead, harness, folder, changed, request=None):
        calls.append((project, action, bead))
        return SimpleNamespace(done=True, said='cd /tmp && codex resume session' if action == 'terminal' else 'Taken back')

    monkeypatch.setattr(act, 'step', step)
    page('open', url + '/joined/')
    page('find', 'role', 'button', 'click', '--name', 'north task')
    page('wait', 'dialog')
    page('find', 'role', 'button', 'click', '--name', 'Hand off to terminal')
    page('wait', '--fn', "document.querySelector('textarea[readonly]')?.value.includes('codex resume session')")
    page('find', 'role', 'button', 'click', '--name', 'Resume agent')
    page('wait', '--text', 'Taken back')
    page('wait', '--fn', "!document.querySelector('textarea[readonly]')")
    project = next(iter(data))
    assert calls == [(project, 'terminal', 'same'), (project, 'resume', 'same')]
