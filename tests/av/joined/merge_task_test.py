import pytest
from avlib.routes import board_posts

pytestmark = pytest.mark.e2e


def test_merge_preview_displays_the_selected_pull(joined_page, monkeypatch):
    page, url, data = joined_page
    calls = []
    def pull(row, body):
        calls.append((row, body['bead']))
        return {'repo': 'owner/repo', 'number': 7, 'title': 'A change', 'base': 'main', 'state': 'open',
                'passkey': {'ready': 'No passkey support', 'registered': False, 'ticket': 'a' * 43, 'register': 'b' * 43}}
    monkeypatch.setattr(board_posts, '_pull', pull)
    page('open', url + '/joined/')
    page('find', 'role', 'button', 'click', '--name', 'north task')
    page('wait', 'dialog')
    page('find', 'role', 'button', 'click', '--name', 'Merge pull request')
    page('wait', '--text', 'owner/repo')
    page('wait', '--text', 'No passkey support')
    assert calls[0][1] == 'same'
    assert str(next(iter(data))) in calls[0][0]
    assert page('eval', "!document.querySelector('[data-merge-confirm]')")['result']


def test_confirm_merge_uses_the_displayed_pull_and_ticket(joined_page, monkeypatch):
    page, url, _ = joined_page
    calls = []
    ticket = 'a' * 43
    monkeypatch.setattr(board_posts, '_pull', lambda row, body: {
        'repo': 'owner/repo', 'number': 7, 'title': 'A change', 'base': 'main', 'state': 'open',
        'passkey': {'ready': '', 'registered': True, 'ticket': ticket, 'register': ''}})
    def merge(row, body):
        calls.append(body)
        return {'done': True, 'said': 'Merged'}
    monkeypatch.setattr(board_posts, '_merge', merge)
    page('open', url + '/joined/')
    page('eval', 'window.open = (url) => { window.passkeyUrl = url; return null; }')
    page('find', 'role', 'button', 'click', '--name', 'north task')
    page('wait', 'dialog')
    page('find', 'role', 'button', 'click', '--name', 'Merge pull request')
    page('wait', '--fn', "document.querySelector('[data-merge-confirm]') && !document.querySelector('[data-merge-confirm]').disabled")
    page('find', 'role', 'button', 'click', '--name', 'Confirm merge')
    page('wait', '--text', 'Merged')
    assert calls[0]['number'] == 7
    assert calls[0]['bead'] == 'same'
    assert calls[0]['ticket'] == ticket
    assert page('eval', 'window.passkeyUrl')['result'].endswith('/passkey/' + ticket)
