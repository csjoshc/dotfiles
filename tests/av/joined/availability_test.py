import pytest
from avlib import board

pytestmark = pytest.mark.e2e


def test_task_actions_follow_the_board_state(joined_page, monkeypatch):
    page, url, data = joined_page
    def actions(issue, _data):
        return ('start',) if issue['title'] == 'north task' else ('resume', 'reply')
    monkeypatch.setattr(board, 'actions', actions)
    page('open', url + '/joined/')
    page('find', 'role', 'button', 'click', '--name', 'north task')
    page('wait', 'dialog')
    assert page('eval', "!!document.querySelector('[data-action=start]')")['result']
    assert not page('eval', "!!document.querySelector('[data-action=resume]')")['result']
    page('press', 'Escape')
    page('wait', '--fn', "!document.querySelector('dialog')")
    page('find', 'role', 'button', 'click', '--name', 'south task')
    page('wait', 'dialog')
    assert page('eval', "!!document.querySelector('[data-action=resume]')")['result']
    assert not page('eval', "!!document.querySelector('[data-action=start]')")['result']
