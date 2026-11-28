import pytest
from avlib import act

pytestmark = pytest.mark.e2e


def test_show_changes_uses_selected_task(joined_page, monkeypatch):
    page, url, data = joined_page
    calls = []

    def changes(project, bead):
        calls.append((project, bead))
        return {'done': False, 'said': 'No changes', 'url': ''}

    monkeypatch.setattr(act, 'view_changes', changes)
    page('open', url + '/joined/')
    page('find', 'role', 'button', 'click', '--name', 'north task')
    page('wait', 'dialog[open]')
    page('find', 'role', 'button', 'click', '--name', 'View changes')
    page('wait', '--text', 'No changes')
    assert calls == [(next(iter(data)), 'same')]
